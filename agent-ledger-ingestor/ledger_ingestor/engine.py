"""Deterministic harness around the agent: idempotency, state machine, policy, atomic commit.

The model call happens between two short critical sections and never inside a
database transaction. A 20-second LMM call holding row locks is how you take
down the rest of the service.
"""

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from .agent import AgentFailed, AgentOutcome, AgentTrace, ExtractionAgent, Extracted, Termination
from .policy import (
    POLICY_VERSION,
    Evaluation,
    PolicyConfig,
    ReasonCode,
    evaluate,
    evaluate_outcome,
    normalize_invoice_number,
    normalize_vendor,
)
from .schemas import Decision, ExtractedInvoice, IngestionRequest
from .store import AuditRecord, InMemoryLedgerDB, InvoiceKey, LedgerEntry, ReviewTask, UniqueViolation

PIPELINE_VERSION = "ledger-ingestor/1.1.0"
IDEMPOTENCY_NAMESPACE = b"ledger-ingest/v2"


class State(StrEnum):
    RECEIVED = "received"
    CLAIMED = "claimed"
    EXTRACTED = "extracted"  # agent finished, successfully or not
    EVALUATED = "evaluated"
    COMMITTED = "committed"
    PENDING_REVIEW = "pending_review"
    REJECTED = "rejected"
    REPLAYED = "replayed"  # idempotency hit, stored result returned
    BUSY = "busy"  # another worker holds the lease


TRANSITIONS: dict[State, frozenset[State]] = {
    State.RECEIVED: frozenset({State.CLAIMED, State.REPLAYED, State.BUSY}),
    State.CLAIMED: frozenset({State.EXTRACTED}),
    State.EXTRACTED: frozenset({State.EVALUATED}),
    State.EVALUATED: frozenset({State.COMMITTED, State.PENDING_REVIEW, State.REJECTED}),
}


class IllegalTransition(Exception):
    pass


class RetryableExtractionError(Exception):
    """The model backend was unreachable. Retry the job; don't page a human about it."""


class Lifecycle:
    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self.state = State.RECEIVED
        self.history: list[tuple[str, str]] = [(State.RECEIVED, now().isoformat())]

    def to(self, new: State) -> None:
        if new not in TRANSITIONS.get(self.state, frozenset()):
            raise IllegalTransition(f"{self.state} -> {new}")
        self.state = new
        self.history.append((new, self._now().isoformat()))


class IngestionResult(BaseModel):
    idempotency_key: str
    status: Literal["committed", "pending_review", "rejected", "in_progress"]
    decision: Decision | None
    reasons: tuple[str, ...]
    ledger_entry_id: str | None
    review_task_id: str | None
    replayed: bool = False


def idempotency_key(req: IngestionRequest) -> str:
    """SHA-256 over length-prefixed fields: tenant and image digest.

    Deliberately excluded:
    - the note: it never reaches the model or the policy, so it cannot change the
      outcome. Keying on it would only let a resubmitter draw a fresh model sample
      by editing one word.
    - the submitter: two employees filing one receipt is a duplicate, not two expenses.
    - received_at, and every pipeline/prompt/model version: upgrading the prompt
      must not make old receipts bookable again.
    """
    h = hashlib.sha256()
    for part in (IDEMPOTENCY_NAMESPACE, req.tenant_id.encode(), hashlib.sha256(req.image).digest()):
        h.update(len(part).to_bytes(8, "big"))
        h.update(part)
    return h.hexdigest()


class IngestionEngine:
    def __init__(
        self,
        agent: ExtractionAgent,
        db: InMemoryLedgerDB,
        policy: PolicyConfig,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        lease: timedelta = timedelta(minutes=5),
        new_id: Callable[[str], str] = lambda prefix: f"{prefix}_{uuid.uuid4().hex[:12]}",
    ) -> None:
        self._agent = agent
        self._db = db
        self._policy = policy
        self._clock = clock
        self._lease = lease
        self._new_id = new_id

    def ingest(
        self, req: IngestionRequest, deadline_at: float | None = None, retry_backend_errors: bool = True
    ) -> IngestionResult:
        """`deadline_at`: the job's time.monotonic() deadline, passed down to the agent.

        `retry_backend_errors=False` is the caller's last attempt: a provider outage
        then becomes a review task instead of RetryableExtractionError, so the
        receipt is never silently dropped.
        """
        key = idempotency_key(req)
        life = Lifecycle(self._clock)

        claim = self._db.try_claim(key, self._lease, self._clock())
        if claim.status == "completed":
            life.to(State.REPLAYED)
            return IngestionResult.model_validate_json(claim.result_json).model_copy(update={"replayed": True})
        if claim.status == "in_progress":
            life.to(State.BUSY)
            return IngestionResult(
                idempotency_key=key, status="in_progress", decision=None, reasons=(), ledger_entry_id=None, review_task_id=None
            )
        life.to(State.CLAIMED)
        token = claim.fencing_token

        try:
            # No locks held here. The note is not passed: it is stored for the reviewer only.
            outcome = self._agent.run(req.image, req.media_type, deadline_at)
            if (
                retry_backend_errors
                and isinstance(outcome, AgentFailed)
                and outcome.trace.termination is Termination.BACKEND_ERROR
            ):
                # A provider outage says nothing about this receipt. Routing it to review
                # would flood the queue during every incident; let the job queue retry.
                raise RetryableExtractionError(outcome.trace.detail)
            life.to(State.EXTRACTED)
            today = self._clock().date()
            evaluation = evaluate_outcome(outcome, self._policy, today)
            life.to(State.EVALUATED)
            try:
                return self._commit(req, key, token, outcome, evaluation, life)
            except UniqueViolation:
                # The database is the last guardrail. Same invoice, different photo or note.
                evaluation = evaluation.model_copy(
                    update={
                        "decision": Decision.HUMAN_REVIEW,
                        "reasons": evaluation.reasons + (ReasonCode.DUPLICATE_INVOICE,),
                        "findings": evaluation.findings + ("duplicate_invoice: invoice already booked or under review",),
                    }
                )
                return self._commit(req, key, token, outcome, evaluation, life)
        except BaseException:
            self._db.release(key, token)  # let a retry claim it now instead of waiting out the lease
            raise

    def _commit(
        self,
        req: IngestionRequest,
        key: str,
        token: int,
        outcome: AgentOutcome,
        evaluation: Evaluation,
        life: Lifecycle,
    ) -> IngestionResult:
        now = self._clock()
        entry_id = review_id = None
        target = {
            Decision.AUTO_APPROVE: State.COMMITTED,
            Decision.HUMAN_REVIEW: State.PENDING_REVIEW,
            Decision.REJECT: State.REJECTED,
        }[evaluation.decision]

        invoice_key = _invoice_key(outcome)
        with self._db.transaction() as tx:
            if evaluation.decision is Decision.AUTO_APPROVE:
                assert isinstance(outcome, Extracted) and evaluation.base_amount_cents is not None
                inv = outcome.invoice
                entry_id = self._new_id("le")
                tx.insert_ledger_entry(
                    LedgerEntry(
                        entry_id=entry_id,
                        tenant_id=req.tenant_id,
                        idempotency_key=key,
                        submitter_id=req.submitter_id,
                        vendor_name=inv.vendor_name,
                        invoice_number=inv.invoice_number,
                        invoice_key=invoice_key,
                        invoice_date=inv.invoice_date,
                        currency=inv.currency,
                        total_cents=inv.total_cents,
                        tax_cents=inv.tax_cents,
                        base_currency=evaluation.base_currency,
                        base_amount_cents=evaluation.base_amount_cents,
                        fx_rate=evaluation.fx_rate,
                        tax_category=inv.tax_category,
                        committed_at=now,
                    )
                )
            else:
                # Rejections get a task too: the submitter is told why, and a human can overturn it.
                review_id = self._new_id("rv")
                tx.insert_review_task(
                    ReviewTask(review_id, req.tenant_id, key, tuple(evaluation.reasons), now, invoice_key)
                )

            result = IngestionResult(
                idempotency_key=key,
                status=target.value,
                decision=evaluation.decision,
                reasons=tuple(evaluation.reasons),
                ledger_entry_id=entry_id,
                review_task_id=review_id,
            )
            history = life.history + [(target.value, now.isoformat())]
            tx.insert_audit(AuditRecord(key, self._audit_json(req, key, outcome, evaluation, history), now))
            tx.complete_idempotency(key, token, result.model_dump_json())

        life.to(target)
        return result

    def _audit_json(self, req, key, outcome: AgentOutcome, evaluation: Evaluation, history) -> str:
        return json.dumps(
            {
                "idempotency_key": key,
                "pipeline_version": PIPELINE_VERSION,
                "policy_version": POLICY_VERSION,
                "policy_config": json.loads(self._policy.model_dump_json()),
                "request": {
                    "tenant_id": req.tenant_id,
                    "submitter_id": req.submitter_id,
                    "image_sha256": hashlib.sha256(req.image).hexdigest(),  # bytes live in blob storage
                    "media_type": req.media_type,
                    "note": req.note,
                    "received_at": req.received_at.isoformat(),
                },
                "agent": {
                    "outcome": type(outcome).__name__,
                    "invoice": json.loads(outcome.invoice.model_dump_json()) if isinstance(outcome, Extracted) else None,
                    "trace": json.loads(outcome.trace.model_dump_json()),
                },
                "evaluation": json.loads(evaluation.model_dump_json()),
                "lifecycle": history,
            },
            sort_keys=True,
        )


def _invoice_key(outcome: AgentOutcome) -> InvoiceKey | None:
    if not isinstance(outcome, Extracted):
        return None
    number = normalize_invoice_number(outcome.invoice.invoice_number)
    return (normalize_vendor(outcome.invoice.vendor_name), number) if number else None


def replay_decision(audit_json: str, policy: PolicyConfig | None = None) -> Evaluation:
    """Re-run the deterministic half of a past decision from its audit record.

    With policy=None the recorded config is used and the result must equal the
    recorded evaluation. Pass a new config to ask "what would the new policy
    have decided?" without calling a model or touching the ledger.
    """
    record = json.loads(audit_json)
    config = policy or PolicyConfig.model_validate(record["policy_config"])
    recorded = Evaluation.model_validate(record["evaluation"])
    trace = AgentTrace.model_validate(record["agent"]["trace"])
    if record["agent"]["invoice"] is None:
        return recorded  # abstained or failed: there is no extraction to re-evaluate
    invoice = ExtractedInvoice.model_validate(record["agent"]["invoice"])
    fresh = evaluate(invoice, trace.tool_executions, config, recorded.evaluated_on)
    if ReasonCode.DUPLICATE_INVOICE in recorded.reasons:
        # Database-raised reasons are facts about ledger state at commit time; carry them.
        fresh = fresh.model_copy(
            update={
                "decision": Decision.HUMAN_REVIEW if fresh.decision is Decision.AUTO_APPROVE else fresh.decision,
                "reasons": fresh.reasons + (ReasonCode.DUPLICATE_INVOICE,),
                "findings": fresh.findings + ("duplicate_invoice: invoice already booked or under review",),
            }
        )
    return fresh
