"""Provider-neutral model interface, an offline scripted backend, and an
OpenAI-compatible adapter (OpenAI, Gemini's OpenAI endpoint, vLLM, Ollama).

The agent loop only ever sees ModelRequest -> ModelResponse. Swapping vendors
is an adapter change, never a change to the loop, the schemas or the policy.
"""

import base64
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol

# ------------------------------------------------------------ message types


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ImagePart:
    media_type: str
    data: bytes


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments_json: str


@dataclass(frozen=True)
class ToolResultPart:
    call_id: str
    content_json: str
    is_error: bool


Part = TextPart | ImagePart | ToolCall | ToolResultPart


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    parts: tuple[Part, ...]


@dataclass(frozen=True)
class ToolSchema:
    name: str
    description: str
    parameters: Mapping


@dataclass(frozen=True)
class ModelRequest:
    messages: tuple[Message, ...]
    tools: tuple[ToolSchema, ...]
    # "required" + a restricted tool list is how the loop forces a terminal answer.
    tool_choice: Literal["auto", "required"]
    temperature: float
    seed: int
    max_output_tokens: int
    timeout_s: float


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ModelResponse:
    text: str | None
    tool_calls: tuple[ToolCall, ...]
    usage: Usage | None  # None when the provider didn't report it; the loop then charges its projection
    model_id: str
    stop_reason: str
    # Provider build identifier (OpenAI system_fingerprint). Same seed + different
    # fingerprint = expect different output. Store it.
    backend_fingerprint: str | None = None


class ModelBackend(Protocol):
    model_id: str

    def complete(self, request: ModelRequest) -> ModelResponse:
        """One model call. Raise on transport failure; never return partial output."""


IMAGE_TOKEN_ESTIMATE = 1_600  # a starting point; calibrate against reported usage for your images


def estimate_tokens(
    messages: tuple[Message, ...] | list[Message],
    tools: tuple[ToolSchema, ...] = (),
    chars_per_token: int = 3,
    image_tokens: int = IMAGE_TOKEN_ESTIMATE,
) -> int:
    """Rough input-token estimate. Tool schemas count: providers bill them as input.

    It is an estimate, not a bound. JSON and digits run closer to 2 characters per
    token than 4, and image cost depends on resolution and on the provider.
    """
    chars = sum(len(t.name) + len(t.description) + len(json.dumps(t.parameters)) for t in tools)
    images = 0
    for message in messages:
        for part in message.parts:
            if isinstance(part, ImagePart):
                images += 1
            elif isinstance(part, TextPart):
                chars += len(part.text)
            elif isinstance(part, ToolCall):
                chars += len(part.name) + len(part.arguments_json)
            elif isinstance(part, ToolResultPart):
                chars += len(part.content_json)
    return chars // chars_per_token + images * image_tokens


# ----------------------------------------------------- scripted vision model


@dataclass(frozen=True)
class Perception:
    """What a vision model would read off one image. Keyed by image SHA-256.

    `fields` is the extraction minus the quote ids, which the scripted model
    fills from real tool results. `first_attempt_patch` is merged into the first
    submission only, to exercise the schema-repair path.
    """

    fields: dict
    first_attempt_patch: dict = field(default_factory=dict)


class ScriptedVisionModel:
    """Deterministic stand-in for the LMM so the pipeline runs offline.

    Perception is scripted; everything else is real: the model only sees what
    is in the request, it issues tool calls by name, reads tool results back
    from the transcript, honours tool_choice, and gets validation errors fed
    back exactly as a real model would.
    """

    model_id = "scripted-vision/1"

    def __init__(self, perceptions: dict[str, Perception], base_currency: str) -> None:
        self._perceptions = perceptions
        self._base = base_currency
        self.calls = 0

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        offered = {t.name for t in request.tools}
        image = next(
            (p for m in request.messages if m.role == "user" for p in m.parts if isinstance(p, ImagePart)), None
        )
        perception = self._perceptions.get(hashlib.sha256(image.data).hexdigest()) if image else None

        names: dict[str, str] = {}
        results: dict[str, tuple[bool, dict]] = {}
        submits = 0
        for message in request.messages:
            for part in message.parts:
                if isinstance(part, ToolCall):
                    names[part.id] = part.name
                    submits += part.name == "submit_extraction"
                elif isinstance(part, ToolResultPart):
                    results[names[part.call_id]] = (not part.is_error, json.loads(part.content_json))

        step = self.calls
        if perception is None:
            calls = [("abstain", {"reason_code": "unreadable", "detail": "no legible document"})]
        else:
            f = perception.fields
            pending = []
            if "lookup_tax_rate" not in results and "lookup_tax_rate" in offered:
                pending.append(
                    (
                        "lookup_tax_rate",
                        {
                            "country": f["vendor_country"],
                            "region": f["vendor_region"],
                            "category": f["tax_category"],
                            "on_date": f["invoice_date"],
                        },
                    )
                )
            if f["currency"] != self._base and "get_fx_rate" not in results and "get_fx_rate" in offered:
                pending.append(
                    ("get_fx_rate", {"from_currency": f["currency"], "to_currency": self._base, "on_date": f["invoice_date"]})
                )
            if pending:
                calls = pending
            else:
                tax_ok, tax = results.get("lookup_tax_rate", (False, {}))
                fx_ok, fx = results.get("get_fx_rate", (False, {}))
                submission = {
                    **f,
                    "tax_rate_quote_id": tax.get("quote_id") if tax_ok else None,
                    "fx_quote_id": fx.get("quote_id") if fx_ok else None,
                }
                if submits == 0:
                    submission.update(perception.first_attempt_patch)
                calls = [("submit_extraction", submission)]

        tool_calls = tuple(
            ToolCall(id=f"call_{step}_{i}", name=name, arguments_json=json.dumps(args))
            for i, (name, args) in enumerate(calls)
            if name in offered
        )
        output = "".join(c.arguments_json for c in tool_calls)
        return ModelResponse(
            text=None,
            tool_calls=tool_calls,
            usage=Usage(input_tokens=estimate_tokens(request.messages, request.tools), output_tokens=len(output) // 3 + 10),
            model_id=self.model_id,
            stop_reason="tool_calls",
            backend_fingerprint="scripted",
        )


# --------------------------------------------------- OpenAI-compatible adapter


def to_openai_messages(messages: tuple[Message, ...]) -> list[dict]:
    """Translate neutral messages to Chat Completions wire format. Pure; unit-tested."""
    out: list[dict] = []
    for m in messages:
        if m.role == "system":
            out.append({"role": "system", "content": "".join(p.text for p in m.parts if isinstance(p, TextPart))})
        elif m.role == "user":
            content = []
            for p in m.parts:
                if isinstance(p, TextPart):
                    content.append({"type": "text", "text": p.text})
                elif isinstance(p, ImagePart):
                    b64 = base64.b64encode(p.data).decode()
                    content.append({"type": "image_url", "image_url": {"url": f"data:{p.media_type};base64,{b64}"}})
            out.append({"role": "user", "content": content})
        elif m.role == "assistant":
            text = "".join(p.text for p in m.parts if isinstance(p, TextPart)) or None
            calls = [
                {"id": p.id, "type": "function", "function": {"name": p.name, "arguments": p.arguments_json}}
                for p in m.parts
                if isinstance(p, ToolCall)
            ]
            msg: dict = {"role": "assistant", "content": text}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        elif m.role == "tool":
            for p in m.parts:
                if isinstance(p, ToolResultPart):
                    out.append({"role": "tool", "tool_call_id": p.call_id, "content": p.content_json})
    return out


class OpenAICompatibleBackend:
    """Chat Completions adapter. Reads OPENAI_API_KEY / OPENAI_BASE_URL from env.

    For Gemini use base_url=https://generativelanguage.googleapis.com/v1beta/openai/
    and a Gemini model id. Reasoning models that reject `temperature` need it
    dropped here; record that in the audit trail as a different config.

    Function definitions are sent non-strict. The schemas already meet the
    structural rules of strict modes (every property required, nullable where
    optional, additionalProperties false), but they also use validation keywords
    such as minLength/maxLength that strict modes may not accept. Switching strict
    on needs a schema pass and a live test; neither has been done.

    `max_completion_tokens` includes reasoning tokens on reasoning models, so a
    small per-step cap can be spent entirely on reasoning and return no tool call.
    The loop treats that like any other non-answer and spends a step.

    SDK retries are off: each request carries the loop's remaining time as its
    timeout, and N internal retries would quietly stretch that to N+1 times the
    deadline. Transport failures surface as backend_error and the job queue
    retries the whole job.
    """

    def __init__(self, model: str, client=None) -> None:
        if client is None:
            from openai import OpenAI

            client = OpenAI(max_retries=0)
        self._client = client
        self.model_id = model

    def complete(self, request: ModelRequest) -> ModelResponse:
        resp = self._client.chat.completions.create(
            model=self.model_id,
            messages=to_openai_messages(request.messages),
            tools=[
                {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": dict(t.parameters)}}
                for t in request.tools
            ],
            tool_choice=request.tool_choice,
            temperature=request.temperature,
            seed=request.seed,
            max_completion_tokens=request.max_output_tokens,
            timeout=request.timeout_s,
        )
        choice = resp.choices[0]
        calls = tuple(
            ToolCall(id=tc.id, name=tc.function.name, arguments_json=tc.function.arguments)
            for tc in (choice.message.tool_calls or [])
        )
        usage = resp.usage
        return ModelResponse(
            text=choice.message.content,
            tool_calls=calls,
            usage=Usage(usage.prompt_tokens, usage.completion_tokens) if usage else None,
            model_id=resp.model,
            stop_reason=choice.finish_reason or "unknown",
            backend_fingerprint=getattr(resp, "system_fingerprint", None),
        )
