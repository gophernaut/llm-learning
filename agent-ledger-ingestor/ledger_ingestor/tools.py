"""Tools the model may call, the mock services behind them, and the executor.

Tool arguments come from the model, so they are untrusted input: every call is
validated against a Pydantic model before the handler runs, every result is
recorded verbatim, and every tool has a per-run call cap.
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, ValidationError

from .money import Currency
from .schemas import Frozen, TaxCategory

log = logging.getLogger(__name__)


class ToolError(Exception):
    """A failure the model is allowed to see and react to."""


def _quote_id(prefix: str, payload: dict) -> str:
    # Deterministic ids: the same lookup always yields the same id, which keeps
    # audit records diffable and replays stable.
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    return f"{prefix}_{digest[:16]}"


# ---------------------------------------------------------------- FX service


class FxRateArgs(Frozen):
    from_currency: Currency
    to_currency: Currency
    on_date: date


class FxQuote(Frozen):
    quote_id: str
    from_currency: Currency
    to_currency: Currency
    on_date: date
    rate: str = Field(description="Decimal string: units of to_currency per 1 from_currency")
    source: str


class MockFxRateService:
    """Stands in for a treasury rates API. Rates are illustrative."""

    SOURCE = "mock-ecb-reference/v1"
    _RATES: dict[tuple[Currency, Currency], str] = {
        (Currency.EUR, Currency.USD): "1.0835",
        (Currency.GBP, Currency.USD): "1.2710",
        (Currency.CHF, Currency.USD): "1.1420",
        (Currency.JPY, Currency.USD): "0.006620",
    }

    def __init__(self, latency_s: float = 0.0) -> None:
        self.latency_s = latency_s
        self.calls = 0

    def quote(self, args: FxRateArgs) -> FxQuote:
        self.calls += 1
        if self.latency_s:
            time.sleep(self.latency_s)
        if args.from_currency == args.to_currency:
            rate = "1"
        else:
            try:
                rate = self._RATES[(args.from_currency, args.to_currency)]
            except KeyError:
                raise ToolError(f"no rate for {args.from_currency}->{args.to_currency}") from None
        payload = {**args.model_dump(mode="json"), "rate": rate, "source": self.SOURCE}
        Decimal(rate)  # fail loudly here, not in the ledger, if the table is corrupt
        return FxQuote(quote_id=_quote_id("fx", payload), rate=rate, source=self.SOURCE, **args.model_dump())


# --------------------------------------------------------------- Tax service


class TaxRateArgs(Frozen):
    country: str = Field(pattern=r"^[A-Z]{2}$")
    region: str | None = Field(default=None, max_length=3)
    category: TaxCategory
    on_date: date


class TaxRateQuote(Frozen):
    quote_id: str
    country: str
    region: str | None
    category: TaxCategory
    on_date: date
    rate_bps: int = Field(strict=True, ge=0, le=10_000, description="Basis points: 825 = 8.25%")
    jurisdiction: str


class MockTaxRateService:
    """Stands in for a tax engine such as Avalara or Vertex. Rates are illustrative, not tax data."""

    # (country, region or None, category or None) -> bps. Most specific match wins.
    _RATES: dict[tuple[str, str | None, TaxCategory | None], int] = {
        ("FR", None, None): 2000,
        ("FR", None, TaxCategory.MEALS): 1000,
        ("FR", None, TaxCategory.LODGING): 1000,
        ("GB", None, None): 2000,
        ("DE", None, None): 1900,
        ("US", "TX", None): 825,
        ("US", "CA", None): 725,
        ("US", "NY", None): 400,
    }

    def __init__(self, latency_s: float = 0.0) -> None:
        self.latency_s = latency_s
        self.calls = 0

    def quote(self, args: TaxRateArgs) -> TaxRateQuote:
        self.calls += 1
        if self.latency_s:
            time.sleep(self.latency_s)
        for key in (
            (args.country, args.region, args.category),
            (args.country, args.region, None),
            (args.country, None, args.category),
            (args.country, None, None),
        ):
            if key in self._RATES:
                bps = self._RATES[key]
                break
        else:
            raise ToolError(f"no tax rate for {args.country}-{args.region or '*'} / {args.category}")
        jurisdiction = args.country + (f"-{args.region}" if args.region else "")
        payload = {**args.model_dump(mode="json"), "rate_bps": bps}
        return TaxRateQuote(
            quote_id=_quote_id("tax", payload), rate_bps=bps, jurisdiction=jurisdiction, **args.model_dump()
        )


# ------------------------------------------------------------ Tool registry


@dataclass(frozen=True)
class ToolSpec:
    name: str
    version: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[BaseModel], BaseModel]
    max_calls_per_run: int
    timeout_s: float

    def parameters_schema(self) -> dict:
        return self.args_model.model_json_schema()


class ToolExecution(Frozen):
    """One tool call exactly as it happened. The audit trail is a list of these."""

    call_id: str
    tool: str
    tool_version: str
    arguments_json: str
    ok: bool
    result_json: str
    latency_ms: float
    cached: bool


class ToolSlots:
    """Per-tool limit on handler threads that are still running, shared by all runs.

    A timed-out handler keeps its thread: we stop waiting, Python can't stop it.
    Without this limit, a few stuck calls fill the pool and every later lookup
    queues behind them and times out. With it, new calls fail fast as "busy".
    A slot is freed when the handler returns, not when we give up on it.
    """

    def __init__(self, specs: list["ToolSpec"], per_tool: int) -> None:
        self._sems = {s.name: threading.BoundedSemaphore(per_tool) for s in specs}

    def try_acquire(self, name: str) -> bool:
        return self._sems[name].acquire(blocking=False)

    def release(self, name: str) -> None:
        self._sems[name].release()


class ToolRunner:
    """Executes tool calls for a single agent run. Not shared across runs."""

    def __init__(self, specs: list[ToolSpec], executor: ThreadPoolExecutor, slots: ToolSlots | None = None) -> None:
        self._specs = {s.name: s for s in specs}
        self._executor = executor
        self._slots = slots or ToolSlots(specs, per_tool=2)
        self._counts: dict[str, int] = {}
        self._cache: dict[tuple[str, str], tuple[bool, str]] = {}
        self.executions: list[ToolExecution] = []

    def execute(self, call_id: str, name: str, arguments_json: str, deadline: float | None = None) -> ToolExecution:
        """`deadline` is the run's time.monotonic() deadline; a tool never outlives it."""
        started = time.perf_counter()
        spec = self._specs.get(name)
        if spec is None:
            return self._record(call_id, name, "unknown", arguments_json, False, _err(f"unknown tool {name!r}"), started)

        try:
            args = spec.args_model.model_validate_json(arguments_json)
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False)
            return self._record(call_id, name, spec.version, arguments_json, False, _err("invalid arguments", errors), started)

        # Models repeat themselves. Identical calls return the recorded result
        # and do not count against the cap or hit the backend again.
        cache_key = (name, args.model_dump_json())
        if cache_key in self._cache:
            ok, result = self._cache[cache_key]
            return self._record(call_id, name, spec.version, arguments_json, ok, result, started, cached=True)

        count = self._counts.get(name, 0)
        if count >= spec.max_calls_per_run:
            return self._record(call_id, name, spec.version, arguments_json, False, _err(f"call cap reached for {name}"), started)

        timeout = spec.timeout_s if deadline is None else min(spec.timeout_s, deadline - time.monotonic())
        if timeout <= 0:
            return self._record(call_id, name, spec.version, arguments_json, False, _err("run deadline exceeded"), started)
        if not self._slots.try_acquire(name):
            return self._record(call_id, name, spec.version, arguments_json, False, _err(f"{name} busy, retry later"), started)
        self._counts[name] = count + 1

        future = self._executor.submit(spec.handler, args)
        future.add_done_callback(lambda _: self._slots.release(name))
        try:
            ok, result = True, future.result(timeout=timeout).model_dump_json()
        except FutureTimeout:
            # The thread keeps running and keeps its slot; we stop waiting.
            ok, result = False, _err(f"{name} timed out after {timeout:.2f}s")
        except ToolError as exc:
            ok, result = False, _err(str(exc))
        except Exception as exc:
            # A bug in our own tool must not crash the run. The model sees only the
            # exception type; the message and traceback go to the log.
            log.exception("tool %s failed (call %s)", name, call_id)
            ok, result = False, _err(f"{name} failed internally ({type(exc).__name__})")
        if ok:  # failures may be transient; a retry is bounded by the cap above
            self._cache[cache_key] = (ok, result)
        return self._record(call_id, name, spec.version, arguments_json, ok, result, started)

    def _record(self, call_id, name, version, arguments_json, ok, result, started, cached=False) -> ToolExecution:
        execution = ToolExecution(
            call_id=call_id,
            tool=name,
            tool_version=version,
            arguments_json=arguments_json,
            ok=ok,
            result_json=result,
            latency_ms=round((time.perf_counter() - started) * 1000, 3),
            cached=cached,
        )
        self.executions.append(execution)
        return execution


def _err(message: str, details: list | None = None) -> str:
    body: dict = {"error": message}
    if details:
        body["details"] = [{"loc": ".".join(map(str, d["loc"])), "msg": d["msg"]} for d in details]
    return json.dumps(body)


def default_tool_specs(fx: MockFxRateService, tax: MockTaxRateService) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="get_fx_rate",
            version="fx/1",
            description="Reference FX rate for converting from_currency into to_currency on a given date. "
            "Returns a quote_id that must be copied into fx_quote_id.",
            args_model=FxRateArgs,
            handler=fx.quote,
            max_calls_per_run=3,
            timeout_s=2.0,
        ),
        ToolSpec(
            name="lookup_tax_rate",
            version="tax/1",
            description="Sales tax / VAT rate for a jurisdiction and expense category on a given date. "
            "Returns a quote_id that must be copied into tax_rate_quote_id.",
            args_model=TaxRateArgs,
            handler=tax.quote,
            max_calls_per_run=3,
            timeout_s=2.0,
        ),
    ]
