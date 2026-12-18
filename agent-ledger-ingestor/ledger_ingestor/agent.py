"""Bounded reasoning loop: image in, ExtractedInvoice (or a typed failure) out.

Termination is guaranteed by construction: the loop body runs at most
`max_steps` times, every iteration makes at most one model call, and the last
iteration only offers terminal tools with tool_choice="required". Token budget
and wall-clock deadline are checked before every call, not after.
"""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ValidationError

from .backends import (
    ImagePart,
    Message,
    ModelBackend,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCall,
    ToolResultPart,
    ToolSchema,
    estimate_tokens,
)
from .schemas import AbstainArgs, ExtractedInvoice
from .tools import ToolExecution, ToolRunner, ToolSlots, ToolSpec

_RETRYABLE_STATUS = frozenset({408, 409, 429})

PROMPT_VERSION = "ledger-extract/2026-11-07.1"

SYSTEM_PROMPT_TEMPLATE = """\
You are the extraction stage of an expense-ledger pipeline. You do not approve, \
reject or comment on expenses. You read one receipt or invoice image and report \
what is printed on it, by calling tools.

Rules:
1. Amounts are integers in the currency's minor unit: cents for USD/EUR/GBP/CHF, \
whole yen for JPY. 12.50 EUR is 1250. Never output a decimal amount.
2. Copy amounts as printed. Do not compute, correct or round them. If the numbers \
do not add up, report them as printed anyway; a later stage checks arithmetic.
3. Call lookup_tax_rate for the vendor's jurisdiction and the expense category on \
the invoice date. Copy its quote_id into tax_rate_quote_id.
4. If the currency is not {base_currency}, call get_fx_rate from the invoice currency \
to {base_currency} on the invoice date. Copy its quote_id into fx_quote_id. \
Otherwise set fx_quote_id to null. Never convert amounts yourself.
5. Choose tax_category from what the document itself shows: the vendor and the \
line items.
6. field_confidence is your probability that each field is read correctly. Use \
values below 0.85 for anything blurred, handwritten, cropped or inferred.
7. If the image is not exactly one legible receipt or invoice, call abstain.
8. Finish by calling submit_extraction exactly once."""

SUBMIT_TOOL = "submit_extraction"
ABSTAIN_TOOL = "abstain"


def _canonical_schema(model: type[BaseModel]) -> dict:
    return model.model_json_schema()


def schema_sha256() -> str:
    blob = json.dumps(_canonical_schema(ExtractedInvoice), sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()


class Termination(StrEnum):
    SUBMITTED = "submitted"
    ABSTAINED = "abstained"
    MAX_STEPS = "max_steps_exhausted"
    TOKEN_BUDGET = "token_budget_exhausted"
    DEADLINE = "deadline_exceeded"
    REPAIRS_EXHAUSTED = "schema_repairs_exhausted"
    BACKEND_ERROR = "backend_error"  # transport/outage: retryable
    BACKEND_REJECTED = "backend_rejected"  # the provider refused this request (4xx): retrying won't help


@dataclass(frozen=True)
class AgentLimits:
    max_steps: int = 6  # model calls, repairs included
    max_repairs: int = 2  # invalid submit_extraction attempts tolerated
    max_total_tokens: int = 40_000  # input + output across all steps
    max_output_tokens: int = 2_000  # per step (includes reasoning tokens on reasoning models)
    deadline_s: float = 60.0  # wall clock for the whole run
    chars_per_token: int = 2  # budget projection errs high: JSON tokenizes densely
    image_tokens: int = 1_600  # per image, for the projection; calibrate on your documents


class StepRecord(BaseModel):
    index: int
    request_sha256: str
    tool_choice: str
    offered_tools: list[str]
    response_text: str | None
    tool_calls: list[dict]
    model_id: str  # what the provider says answered (e.g. a dated snapshot), not what we asked for
    input_tokens: int
    output_tokens: int
    usage_reported: bool  # False: the token counts are our projection, not the provider's
    latency_ms: float
    stop_reason: str
    backend_fingerprint: str | None


class AgentTrace(BaseModel):
    """Everything needed to explain a decision without re-running the model."""

    prompt_version: str
    prompt_sha256: str
    schema_sha256: str
    model_id: str
    temperature: float
    seed: int
    limits: dict
    steps: list[StepRecord] = []
    tool_executions: list[ToolExecution] = []
    validation_errors: list[list[dict]] = []
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    termination: Termination | None = None
    detail: str | None = None


@dataclass(frozen=True)
class Extracted:
    invoice: ExtractedInvoice
    trace: AgentTrace


@dataclass(frozen=True)
class Abstained:
    reason: AbstainArgs
    trace: AgentTrace


@dataclass(frozen=True)
class AgentFailed:
    trace: AgentTrace


AgentOutcome = Extracted | Abstained | AgentFailed


def _request_digest(request: ModelRequest) -> str:
    h = hashlib.sha256()
    for m in request.messages:
        h.update(m.role.encode())
        for p in m.parts:
            if isinstance(p, ImagePart):
                h.update(hashlib.sha256(p.data).digest())
            else:
                h.update(repr(p).encode())
    h.update(json.dumps([t.name for t in request.tools]).encode())
    h.update(f"{request.tool_choice}|{request.temperature}|{request.seed}".encode())
    return h.hexdigest()


class ExtractionAgent:
    def __init__(
        self,
        backend: ModelBackend,
        tool_specs: list[ToolSpec],
        base_currency: str,
        limits: AgentLimits = AgentLimits(),
        temperature: float = 0.0,
        seed: int = 7,
    ) -> None:
        self._backend = backend
        self._specs = tool_specs
        self._limits = limits
        self._temperature = temperature
        self._seed = seed
        self._executor = ThreadPoolExecutor(max_workers=2 * len(tool_specs) or 1, thread_name_prefix="tool")
        self._tool_slots = ToolSlots(tool_specs, per_tool=2)  # shared across runs, like the pool
        self.system_prompt = SYSTEM_PROMPT_TEMPLATE.format(base_currency=base_currency)
        self.prompt_sha256 = hashlib.sha256(self.system_prompt.encode()).hexdigest()

        self._lookup_tools = tuple(ToolSchema(s.name, s.description, s.parameters_schema()) for s in tool_specs)
        self._terminal_tools = (
            ToolSchema(SUBMIT_TOOL, "Submit the final extraction. Call exactly once.", _canonical_schema(ExtractedInvoice)),
            ToolSchema(ABSTAIN_TOOL, "Declare the image unprocessable instead of guessing.", _canonical_schema(AbstainArgs)),
        )

    def run(self, image: bytes, media_type: str, deadline_at: float | None = None) -> AgentOutcome:
        """The submitter's note is deliberately not a parameter.

        Its only legitimate use would be hinting tax_category, and tax_category
        selects the auto-approve limit. Untrusted text with a path to a limit is
        a path to an approval, so the note goes to the reviewer and the audit
        record, never into the prompt.

        `deadline_at` is an outer time.monotonic() deadline (the job's). The run
        stops at whichever comes first, its own deadline_s or that one.
        """
        lim = self._limits
        trace = AgentTrace(
            prompt_version=PROMPT_VERSION,
            prompt_sha256=self.prompt_sha256,
            schema_sha256=schema_sha256(),
            model_id=self._backend.model_id,
            temperature=self._temperature,
            seed=self._seed,
            limits=lim.__dict__,
        )
        messages: list[Message] = [
            Message("system", (TextPart(self.system_prompt),)),
            Message("user", (TextPart("Extract this document."), ImagePart(media_type, image))),
        ]
        runner = ToolRunner(self._specs, self._executor, self._tool_slots)
        deadline = time.monotonic() + lim.deadline_s
        if deadline_at is not None:
            deadline = min(deadline, deadline_at)
        repairs = 0

        def finish(outcome_cls, termination: Termination, detail: str | None = None, **kw):
            trace.termination = termination
            trace.detail = detail
            trace.tool_executions = list(runner.executions)
            return outcome_cls(trace=trace, **kw)

        for step in range(lim.max_steps):
            final_step = step == lim.max_steps - 1
            tools = self._terminal_tools if final_step else self._lookup_tools + self._terminal_tools

            remaining_s = deadline - time.monotonic()
            if remaining_s <= 0:
                return finish(AgentFailed, Termination.DEADLINE)
            spent = trace.total_input_tokens + trace.total_output_tokens
            projected = estimate_tokens(messages, tools, lim.chars_per_token, lim.image_tokens) + lim.max_output_tokens
            if spent + projected > lim.max_total_tokens:
                return finish(AgentFailed, Termination.TOKEN_BUDGET, f"spent={spent} projected={projected}")

            request = ModelRequest(
                messages=tuple(messages),
                tools=tools,
                tool_choice="required" if final_step else "auto",
                temperature=self._temperature,
                seed=self._seed,
                max_output_tokens=lim.max_output_tokens,
                timeout_s=remaining_s,
            )
            started = time.perf_counter()
            try:
                response = self._backend.complete(request)
            except Exception as exc:
                # A 4xx (other than timeout/conflict/rate limit) means the provider refused this
                # request; retrying the job would fail the same way, so a human looks at it.
                # Anything else ends the run as retryable; the engine decides retry vs. review.
                status = getattr(exc, "status_code", None)
                rejected = isinstance(status, int) and 400 <= status < 500 and status not in _RETRYABLE_STATUS
                termination = Termination.BACKEND_REJECTED if rejected else Termination.BACKEND_ERROR
                return finish(AgentFailed, termination, f"{type(exc).__name__}: {exc}")
            self._record_step(trace, step, request, response, started, projected)

            parts = ((TextPart(response.text),) if response.text else ()) + response.tool_calls
            if parts:  # an empty assistant message makes the next Chat Completions request invalid
                messages.append(Message("assistant", parts))
            if not response.tool_calls:
                messages.append(Message("user", (TextPart("Respond only by calling one of the provided tools."),)))
                continue

            terminal = next((c for c in response.tool_calls if c.name in (SUBMIT_TOOL, ABSTAIN_TOOL)), None)
            results: list[ToolResultPart] = []
            for call in response.tool_calls:
                if call is terminal:
                    continue
                if terminal is not None or call.name not in {t.name for t in tools}:
                    # Every tool_call id needs a result or the next request is malformed.
                    results.append(ToolResultPart(call.id, json.dumps({"error": "not executed"}), True))
                    continue
                execution = runner.execute(call.id, call.name, call.arguments_json, deadline)
                results.append(ToolResultPart(call.id, execution.result_json, not execution.ok))

            if terminal is not None:
                parsed, errors = self._parse_terminal(terminal)
                if parsed is not None:
                    if isinstance(parsed, AbstainArgs):
                        return finish(Abstained, Termination.ABSTAINED, parsed.reason_code, reason=parsed)
                    return finish(Extracted, Termination.SUBMITTED, invoice=parsed)
                repairs += 1
                trace.validation_errors.append(errors)
                if repairs > lim.max_repairs:
                    return finish(AgentFailed, Termination.REPAIRS_EXHAUSTED, json.dumps(errors))
                results.append(
                    ToolResultPart(terminal.id, json.dumps({"error": "schema validation failed", "details": errors}), True)
                )

            messages.append(Message("tool", tuple(results)))

        return finish(AgentFailed, Termination.MAX_STEPS)

    @staticmethod
    def _parse_terminal(call: ToolCall) -> tuple[ExtractedInvoice | AbstainArgs | None, list[dict]]:
        model = ExtractedInvoice if call.name == SUBMIT_TOOL else AbstainArgs
        try:
            return model.model_validate_json(call.arguments_json), []
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False)
            return None, [{"loc": ".".join(map(str, e["loc"])), "msg": e["msg"]} for e in errors]

    @staticmethod
    def _record_step(
        trace: AgentTrace, step: int, request: ModelRequest, response: ModelResponse, started: float, projected: int
    ):
        # No reported usage must not mean free: charge what we projected for the call.
        input_tokens = response.usage.input_tokens if response.usage else projected - request.max_output_tokens
        output_tokens = response.usage.output_tokens if response.usage else request.max_output_tokens
        trace.total_input_tokens += input_tokens
        trace.total_output_tokens += output_tokens
        trace.steps.append(
            StepRecord(
                index=step,
                request_sha256=_request_digest(request),
                tool_choice=request.tool_choice,
                offered_tools=[t.name for t in request.tools],
                response_text=response.text,
                tool_calls=[{"id": c.id, "name": c.name, "arguments_json": c.arguments_json} for c in response.tool_calls],
                model_id=response.model_id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                usage_reported=response.usage is not None,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                stop_reason=response.stop_reason,
                backend_fingerprint=response.backend_fingerprint,
            )
        )
