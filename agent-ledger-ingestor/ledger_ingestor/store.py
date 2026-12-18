"""In-memory stand-in for Postgres: idempotency leases with fencing tokens,
all-or-nothing transactions, and a unique constraint the model cannot argue with.
Both booked ledger rows and pending review tasks claim their invoice number.

The SQL each method stands in for is in its docstring.
"""

import itertools
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal


class UniqueViolation(Exception):
    pass


class StaleLease(Exception):
    """Our lease expired and another worker claimed the key. Our writes must not land."""


class InjectedFault(Exception):
    pass


# (vendor_normalized, invoice_number_normalized): what UNIQUE is enforced on.
InvoiceKey = tuple[str, str]


@dataclass(frozen=True)
class LedgerEntry:
    entry_id: str
    tenant_id: str
    idempotency_key: str
    submitter_id: str
    vendor_name: str
    invoice_number: str | None
    invoice_key: InvoiceKey | None
    invoice_date: date
    currency: str
    total_cents: int
    tax_cents: int
    base_currency: str
    base_amount_cents: int
    fx_rate: str | None
    tax_category: str
    committed_at: datetime


@dataclass(frozen=True)
class ReviewTask:
    task_id: str
    tenant_id: str
    idempotency_key: str
    reasons: tuple[str, ...]
    created_at: datetime
    # A pending review reserves its invoice, so re-uploading the document cannot
    # draw a fresh model sample and get it auto-approved while a human looks at it.
    invoice_key: InvoiceKey | None = None


@dataclass(frozen=True)
class AuditRecord:
    idempotency_key: str
    record_json: str
    created_at: datetime


@dataclass
class IdempotencyRow:
    key: str
    state: Literal["in_progress", "completed"]
    fencing_token: int
    lease_expires_at: datetime
    result_json: str | None = None


@dataclass(frozen=True)
class Claim:
    status: Literal["acquired", "in_progress", "completed"]
    fencing_token: int | None = None
    result_json: str | None = None


@dataclass
class Transaction:
    ledger: list[LedgerEntry] = field(default_factory=list)
    reviews: list[ReviewTask] = field(default_factory=list)
    audits: list[AuditRecord] = field(default_factory=list)
    completion: tuple[str, int, str] | None = None  # (key, fencing_token, result_json)

    def insert_ledger_entry(self, entry: LedgerEntry) -> None:
        self.ledger.append(entry)

    def insert_review_task(self, task: ReviewTask) -> None:
        self.reviews.append(task)

    def insert_audit(self, record: AuditRecord) -> None:
        self.audits.append(record)

    def complete_idempotency(self, key: str, fencing_token: int, result_json: str) -> None:
        self.completion = (key, fencing_token, result_json)


class InMemoryLedgerDB:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens = itertools.count(1)
        self.idempotency: dict[str, IdempotencyRow] = {}
        self.ledger: dict[str, LedgerEntry] = {}
        self.reviews: dict[str, ReviewTask] = {}
        self.audits: list[AuditRecord] = []
        # invoice_claims (tenant_id, vendor_normalized, invoice_number_normalized) PRIMARY KEY
        self.invoice_claims: dict[tuple[str, str, str], Literal["ledger", "review"]] = {}
        self.fail_next_commit = False

    def try_claim(self, key: str, lease: timedelta, now: datetime) -> Claim:
        """INSERT INTO idempotency (key, state, token, lease_expires_at)
             VALUES ($1, 'in_progress', nextval('fence'), now() + $2)
        ON CONFLICT (key) DO UPDATE
             SET token = nextval('fence'), lease_expires_at = now() + $2
           WHERE idempotency.state = 'in_progress' AND idempotency.lease_expires_at < now()
        RETURNING token;  -- no row returned: SELECT state, result_json to tell completed from busy
        """
        with self._lock:
            row = self.idempotency.get(key)
            if row is not None and row.state == "completed":
                return Claim("completed", result_json=row.result_json)
            if row is not None and row.lease_expires_at > now:
                return Claim("in_progress")
            token = next(self._tokens)  # strictly increasing: a takeover always gets a larger token
            self.idempotency[key] = IdempotencyRow(key, "in_progress", token, now + lease)
            return Claim("acquired", fencing_token=token)

    def release(self, key: str, fencing_token: int) -> None:
        """DELETE FROM idempotency WHERE key = $1 AND token = $2 AND state = 'in_progress'"""
        with self._lock:
            row = self.idempotency.get(key)
            if row and row.state == "in_progress" and row.fencing_token == fencing_token:
                del self.idempotency[key]

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        """BEGIN / COMMIT. Writes are staged and applied under one lock, or not at all."""
        tx = Transaction()
        yield tx
        with self._lock:
            if tx.completion is not None:
                key, token, _ = tx.completion
                row = self.idempotency.get(key)
                if row is None or row.state != "in_progress" or row.fencing_token != token:
                    raise StaleLease(key)
            new_claims: dict[tuple[str, str, str], Literal["ledger", "review"]] = {}
            for entry in tx.ledger:
                # INSERT INTO invoice_claims ... (no ON CONFLICT: a booked or reviewed invoice is a hard stop)
                if entry.invoice_key is not None:
                    idx = (entry.tenant_id, *entry.invoice_key)
                    held_by = self.invoice_claims.get(idx) or new_claims.get(idx)
                    if held_by is not None:
                        raise UniqueViolation(f"invoice already claimed by {held_by}: {idx}")
                    new_claims[idx] = "ledger"
            for task in tx.reviews:
                # INSERT INTO invoice_claims ... ON CONFLICT DO NOTHING (two reviews of one invoice are fine)
                if task.invoice_key is not None:
                    idx = (task.tenant_id, *task.invoice_key)
                    if idx not in self.invoice_claims:
                        new_claims.setdefault(idx, "review")
            if self.fail_next_commit:
                self.fail_next_commit = False
                raise InjectedFault("simulated crash before COMMIT")
            # Point of no return: nothing below can fail.
            for entry in tx.ledger:
                self.ledger[entry.entry_id] = entry
            self.invoice_claims.update(new_claims)
            for task in tx.reviews:
                self.reviews[task.task_id] = task
            self.audits.extend(tx.audits)
            if tx.completion is not None:
                key, _, result_json = tx.completion
                row = self.idempotency[key]
                row.state, row.result_json = "completed", result_json

    def audit_for(self, key: str) -> AuditRecord:
        return next(a for a in reversed(self.audits) if a.idempotency_key == key)
