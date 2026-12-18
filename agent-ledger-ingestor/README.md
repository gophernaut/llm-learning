# Agent Ledger Ingestor

Companion code for the article **"Replacing the Controller: Designing Agent-Driven Backends with LMMs and Deterministic Guardrails"** ([`article/post.md`](article/post.md)).

A multimodal model reads receipt/invoice images inside a bounded tool-calling loop. A deterministic engine does everything that matters: arithmetic, currency conversion, limits, uniqueness, commits.

```
upload ─▶ SHA-256 idempotency + lease ─▶ bounded LMM loop (tax/FX tools) ─▶ strict Pydantic schema
       ─▶ pure policy evaluate() ─▶ one atomic, fenced commit: ledger row | review task + audit
```

## Run

```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
venv/bin/python demo.py                 # offline: scripted vision backend
venv/bin/python -m unittest -v          # 41 tests
```

Real model, any OpenAI-compatible endpoint (OpenAI, Gemini's `/v1beta/openai/`, vLLM, Ollama):

```bash
OPENAI_API_KEY=... OPENAI_MODEL=... [OPENAI_BASE_URL=...] venv/bin/python demo.py --backend openai
```

The adapter is covered by a message-translation test but has not been run against a live endpoint.

## Layout

| Path | What |
|---|---|
| `ledger_ingestor/money.py` | integer minor units, `Decimal` FX, banker's rounding |
| `ledger_ingestor/schemas.py` | typed I/O bus: strict-int cents, `extra="forbid"` |
| `ledger_ingestor/tools.py` | mock tax/FX services, validated, capped, cached tool executor |
| `ledger_ingestor/backends.py` | provider-neutral messages, `ScriptedVisionModel`, `OpenAICompatibleBackend` |
| `ledger_ingestor/agent.py` | bounded loop: step cap, token projection, deadline, forced terminal tools, repairs |
| `ledger_ingestor/policy.py` | deterministic rules → `Decision` + reason codes; quote-id verification |
| `ledger_ingestor/store.py` | in-memory Postgres stand-in: leases, fencing tokens, atomic tx, invoice claims (`UNIQUE`) |
| `ledger_ingestor/engine.py` | harness + state machine + `replay_decision` |
| `ledger_ingestor/worker.py` | asyncio pool for the `202 Accepted` path |
| `samples/` | two rendered sample documents (`scripts/make_samples.py`, needs Pillow) |

## Article

Edit `article/post.src.md`, then `venv/bin/python scripts/build_article.py`. It inlines the few code listings verbatim from the source (by AST symbol) and pastes in live demo output, so what the article shows can't drift from the code.

Tax and FX rates are illustrative mock tables, not tax data.
