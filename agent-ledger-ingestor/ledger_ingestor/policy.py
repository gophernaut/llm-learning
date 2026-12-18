"""Deterministic business rules. Pure functions of (extraction, tool results, config, date).

Nothing in here reads the submitter note, calls a model, or reads the clock.
Same inputs, same decision, forever: that is what makes replay possible.
"""

import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from .agent import Abstained, AgentFailed, AgentOutcome, Extracted
from .money import Currency, convert_minor, tax_in_gross, tax_on_net
from .schemas import Decision, ExtractedInvoice, TaxCategory
from .tools import FxQuote, TaxRateQuote, ToolExecution

POLICY_VERSION = "expense-policy/2026-11-01"


class ReasonCode(StrEnum):
    AGENT_FAILED = "agent_failed"
    AGENT_ABSTAINED = "agent_abstained"
    LOW_CONFIDENCE = "low_confidence"
    LINE_ITEM_ARITHMETIC = "line_item_arithmetic"
    LINES_DONT_SUM = "lines_dont_sum"
    TOTAL_MISMATCH = "subtotal_plus_tax_ne_total"
    TAX_RATE_UNVERIFIED = "tax_rate_unverified"
    TAX_MISMATCH = "tax_mismatch"
    FX_QUOTE_UNVERIFIED = "fx_quote_unverified"
    OVER_AUTO_APPROVE_LIMIT = "over_auto_approve_limit"
    OVER_HARD_LIMIT = "over_hard_limit"
    FUTURE_DATED = "future_dated"
    STALE_INVOICE = "stale_invoice"
    BLOCKED_VENDOR = "blocked_vendor"
    INVOICE_NUMBER_UNREADABLE = "invoice_number_unreadable"
    POLICY_ERROR = "policy_error"  # evaluate() raised: a bug in our code, never an approval
    DUPLICATE_INVOICE = "duplicate_invoice"  # raised by the database, not by evaluate()


REJECT_REASONS = frozenset({ReasonCode.BLOCKED_VENDOR, ReasonCode.OVER_HARD_LIMIT})


class PolicyConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    base_currency: Currency = Currency.USD
    auto_approve_limit_cents: dict[TaxCategory, int] = Field(
        default_factory=lambda: {
            TaxCategory.MEALS: 15_000,
            TaxCategory.TRAVEL: 75_000,
            TaxCategory.LODGING: 60_000,
            TaxCategory.SOFTWARE: 100_000,
            TaxCategory.OFFICE_SUPPLIES: 25_000,
        }
    )
    default_auto_approve_limit_cents: int = 10_000
    hard_limit_cents: int = 2_500_000
    min_field_confidence: float = 0.85
    max_invoice_age_days: int = 90
    blocked_vendors: frozenset[str] = frozenset({"acme gift cards"})


class Evaluation(BaseModel):
    model_config = ConfigDict(frozen=True)

    decision: Decision
    reasons: tuple[ReasonCode, ...]
    findings: tuple[str, ...]
    base_currency: Currency
    base_amount_cents: int | None
    fx_rate: str | None
    expected_tax_cents: int | None
    policy_version: str = POLICY_VERSION
    evaluated_on: date


_LEGAL_SUFFIXES = frozenset(
    "inc incorporated llc llp lp ltd limited corp corporation co company plc pte pty "
    "gmbh ag kg ug sa sas sarl sl srl spa bv nv oy ab as kk".split()
)
# Words a model may read in front of the number itself: "No. 004817", "Invoice #NWA-...".
_INVOICE_PREFIXES = frozenset("invoice inv no nr num number ticket receipt bill facture rechnung ref".split())


def normalize_vendor(name: str) -> str:
    """Fold the spellings a model may read off one vendor into one key.

    'Northwind Analytics, Inc.' and 'NORTHWIND ANALYTICS INC' must collide, or
    the unique constraint is only as good as the model's punctuation.
    """
    text = unicodedata.normalize("NFKD", name.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))  # cafe == café
    text = text.replace(".", "")  # 'L.L.C.' -> 'llc', 'S.A.R.L.' -> 'sarl'
    words = re.sub(r"[^\w\s]", " ", text).split()
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def normalize_invoice_number(number: str | None) -> str | None:
    """'NWA-2026-10-3391', 'Invoice #NWA 2026 10 3391' and 'No. 004817' vs '4817'.

    Separators, leading label words and leading zeros go. Folding too much only
    sends a false duplicate to a human; folding too little books an invoice twice.
    """
    if number is None:
        return None
    tokens = re.findall(r"[0-9a-z]+", number.casefold())
    while tokens and tokens[0] in _INVOICE_PREFIXES:
        tokens.pop(0)
    return "".join(tokens).lstrip("0") or None


def _find_quote(executions: Sequence[ToolExecution], tool: str, quote_id: str | None, model):
    """Resolve a quote id the model claims to have used against what the tools actually returned."""
    if quote_id is None:
        return None
    for ex in executions:
        if ex.tool == tool and ex.ok:
            quote = model.model_validate_json(ex.result_json)
            if quote.quote_id == quote_id:
                return quote
    return None


def evaluate(
    invoice: ExtractedInvoice, executions: Sequence[ToolExecution], config: PolicyConfig, today: date
) -> Evaluation:
    reasons: list[ReasonCode] = []
    findings: list[str] = []

    def flag(code: ReasonCode, detail: str) -> None:
        if code not in reasons:
            reasons.append(code)
        findings.append(f"{code}: {detail}")

    # 1. Arithmetic, recomputed from printed values. The model was told not to do math.
    for i, item in enumerate(invoice.line_items):
        if item.quantity * item.unit_price_cents != item.line_total_cents:
            flag(ReasonCode.LINE_ITEM_ARITHMETIC, f"line {i}: {item.quantity}x{item.unit_price_cents}!={item.line_total_cents}")
    lines_sum = sum(item.line_total_cents for item in invoice.line_items)
    lines_target = invoice.total_cents if invoice.prices_include_tax else invoice.subtotal_cents
    if lines_sum != lines_target:
        flag(ReasonCode.LINES_DONT_SUM, f"lines={lines_sum} expected={lines_target}")
    if invoice.subtotal_cents + invoice.tax_cents != invoice.total_cents:
        flag(ReasonCode.TOTAL_MISMATCH, f"{invoice.subtotal_cents}+{invoice.tax_cents}!={invoice.total_cents}")

    # 2. Tax: the rate must come from a recorded tool result that matches the invoice.
    expected_tax = None
    tax_quote = _find_quote(executions, "lookup_tax_rate", invoice.tax_rate_quote_id, TaxRateQuote)
    if (
        tax_quote is None
        or tax_quote.country != invoice.vendor_country
        or tax_quote.region != invoice.vendor_region
        or tax_quote.category != invoice.tax_category
        or tax_quote.on_date != invoice.invoice_date
    ):
        flag(ReasonCode.TAX_RATE_UNVERIFIED, f"quote {invoice.tax_rate_quote_id!r} missing or does not match invoice")
    else:
        expected_tax = (
            tax_in_gross(invoice.total_cents, tax_quote.rate_bps)
            if invoice.prices_include_tax
            else tax_on_net(invoice.subtotal_cents, tax_quote.rate_bps)
        )
        tolerance = len(invoice.line_items)  # one minor unit of per-line rounding
        if abs(expected_tax - invoice.tax_cents) > tolerance:
            flag(ReasonCode.TAX_MISMATCH, f"printed={invoice.tax_cents} expected={expected_tax} @ {tax_quote.rate_bps}bps")

    # 3. Currency: conversion happens here, with Decimal, from the recorded rate.
    base_amount, fx_rate = None, None
    if invoice.currency == config.base_currency:
        base_amount = invoice.total_cents
    else:
        fx = _find_quote(executions, "get_fx_rate", invoice.fx_quote_id, FxQuote)
        if (
            fx is None
            or fx.from_currency != invoice.currency
            or fx.to_currency != config.base_currency
            or fx.on_date != invoice.invoice_date
        ):
            flag(ReasonCode.FX_QUOTE_UNVERIFIED, f"quote {invoice.fx_quote_id!r} missing or does not match invoice")
        else:
            fx_rate = fx.rate
            base_amount = convert_minor(invoice.total_cents, invoice.currency, config.base_currency, Decimal(fx.rate))

    # 4. Limits, in base currency. No verified amount means no auto-approval.
    if base_amount is not None:
        limit = config.auto_approve_limit_cents.get(invoice.tax_category, config.default_auto_approve_limit_cents)
        if base_amount > config.hard_limit_cents:
            flag(ReasonCode.OVER_HARD_LIMIT, f"{base_amount} > {config.hard_limit_cents}")
        elif base_amount > limit:
            flag(ReasonCode.OVER_AUTO_APPROVE_LIMIT, f"{base_amount} > {limit} ({invoice.tax_category})")

    # 5. Dates. `today` is an argument so replays are exact.
    if invoice.invoice_date > today:
        flag(ReasonCode.FUTURE_DATED, f"{invoice.invoice_date} > {today}")
    elif (today - invoice.invoice_date).days > config.max_invoice_age_days:
        flag(ReasonCode.STALE_INVOICE, f"{(today - invoice.invoice_date).days} days old")

    # 6. Self-reported confidence can only add scrutiny, never remove it.
    lowest_field, lowest = min(invoice.field_confidence.model_dump().items(), key=lambda kv: kv[1])
    if lowest < config.min_field_confidence:
        flag(ReasonCode.LOW_CONFIDENCE, f"{lowest_field}={lowest}")

    # The invoice number is the duplicate key. A number that normalizes to nothing
    # would silently skip the invoice claim, so it has to be looked at.
    if invoice.invoice_number is not None and normalize_invoice_number(invoice.invoice_number) is None:
        flag(ReasonCode.INVOICE_NUMBER_UNREADABLE, repr(invoice.invoice_number))

    # Both sides through the same normalizer: config may say "Acme Gift Cards, Inc."
    if normalize_vendor(invoice.vendor_name) in {normalize_vendor(v) for v in config.blocked_vendors}:
        flag(ReasonCode.BLOCKED_VENDOR, invoice.vendor_name)

    if any(r in REJECT_REASONS for r in reasons):
        decision = Decision.REJECT
    elif reasons:
        decision = Decision.HUMAN_REVIEW
    else:
        decision = Decision.AUTO_APPROVE

    return Evaluation(
        decision=decision,
        reasons=tuple(reasons),
        findings=tuple(findings),
        base_currency=config.base_currency,
        base_amount_cents=base_amount,
        fx_rate=fx_rate,
        expected_tax_cents=expected_tax,
        evaluated_on=today,
    )


def evaluate_outcome(outcome: AgentOutcome, config: PolicyConfig, today: date) -> Evaluation:
    """Agent failure is not a pipeline failure. It is a review task with a reason."""
    if isinstance(outcome, Extracted):
        try:
            return evaluate(outcome.invoice, outcome.trace.tool_executions, config, today)
        except Exception as exc:  # a bug here must become a review task, never a lost receipt
            return review_evaluation(ReasonCode.POLICY_ERROR, f"{type(exc).__name__}: {exc}", config, today)
    if isinstance(outcome, Abstained):
        code, detail = ReasonCode.AGENT_ABSTAINED, f"{outcome.reason.reason_code}: {outcome.reason.detail}"
    elif isinstance(outcome, AgentFailed):
        code, detail = ReasonCode.AGENT_FAILED, f"{outcome.trace.termination}: {outcome.trace.detail or ''}"
    else:
        raise TypeError(type(outcome))
    return review_evaluation(code, detail, config, today)


def review_evaluation(code: ReasonCode, detail: str, config: PolicyConfig, today: date) -> Evaluation:
    return Evaluation(
        decision=Decision.HUMAN_REVIEW,
        reasons=(code,),
        findings=(f"{code}: {detail}",),
        base_currency=config.base_currency,
        base_amount_cents=None,
        fx_rate=None,
        expected_tax_cents=None,
        evaluated_on=today,
    )
