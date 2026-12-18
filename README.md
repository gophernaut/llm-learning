# llm-learning

Hands-on experiments with LLMs, AI agents and the infrastructure around them. Each folder is a self-contained project, and most of them are the companion code for a post on [antonau.tech](https://antonau.tech).

## Why this repo exists

Writing about LLMs is easy to get wrong when it's based on vendor docs and other people's blog posts. Claims about latency, tool calling, fine-tuning gains or agent safety often don't hold up once you actually run the code. So the rule here is simple: **every article is backed by code that runs, and every number in it comes from a run you can repeat.**

The repo is for:

- **Learning by building.** Each project takes one idea (a small model calling tools, a fine-tune, an agent sandbox, guardrails around an agent) and builds the smallest version that still shows the interesting behavior.
- **Keeping articles honest.** The posts link here. The code, prompts, transcripts, benchmark logs and charts behind every claim are kept next to the text, so readers can check them and I can re-run them later.
- **Reuse.** Patterns that worked in one project (typed tool boundaries, deterministic policy around a model, bounded agent loops) are picked up again in the next one.

It's a learning repo, not a library. The code is meant to be read and run, not imported as a dependency.

## Projects

| Folder | What it is | Stack | Post |
|---|---|---|---|
| [`vae-spam-detector/`](vae-spam-detector/) | Unsupervised spam detection: a VAE and an autoencoder trained only on ham (UCI SMS Spam Collection), flagging spam by reconstruction error. Compared with a supervised logistic-regression baseline. | Python, PyTorch, sentence-transformers, scikit-learn | not published |
| [`smollm3-local-support-agent/`](smollm3-local-support-agent/) | A customer-support agent running SmolLM3-3B locally on Apple Silicon with one order-lookup tool. Compares think and no-think modes and adds guardrails. Saved transcripts are in `transcripts/`. | Python, MLX (`mlx-lm`) | [A Local Support Agent with SmolLM3](https://antonau.tech/posts/2026/09/smollm3-local-support-agent/) |
| [`smollm3-go-finetuning-for-tests-generation/`](smollm3-go-finetuning-for-tests-generation/) | QLoRA fine-tune of SmolLM3-3B to write Go unit tests, scored by whether the tests compile and pass `go test`, plus an agentic retry loop that feeds compiler errors back. Includes a Colab notebook and the result JSON. | Python, transformers, TRL, PEFT, bitsandbytes | [I Taught a Small LLM to Write Go Tests](https://antonau.tech/posts/2026/09/smollm3-go-test-generation/) |
| [`incident-response-swarm/`](incident-response-swarm/) | An incident-triage pipeline (Triage → Diagnostics → Remediation → Reviewer) where each agent only gets the tools it needs, policy is Go code, and the one mutating action needs human confirmation. Runs against an in-memory cluster. | Go, ADK-Go, OpenAI or Gemini | [Don't Give the On-Call Bot kubectl](https://antonau.tech/posts/2026/10/dont-give-oncall-bot-kubectl/) |
| [`agents-micro-vm/`](agents-micro-vm/) | One Firecracker microVM per agent session: copy-on-write snapshot forks, idle-aware hibernation, and a guest with no NIC whose only way out is a credential-injecting proxy over vsock. Includes benchmark logs from bare metal and nested virtualization. | Go, Firecracker, KVM | [Google Described Its Agent Sandbox. I Built One with Firecracker and Measured It](https://antonau.tech/posts/2026/11/agents-microvm-firecracker/) |
| [`agent-ledger-ingestor/`](agent-ledger-ingestor/) | A multimodal model reads receipts and invoices in a bounded tool-calling loop. Deterministic code handles money, FX, limits, deduplication and the commit. Runs offline with a scripted model. | Python, Pydantic, any OpenAI-compatible API | [Replacing the Controller](https://antonau.tech/posts/2026/11/agent-ledger-ingestor/) |
| [`systemap-article/`](systemap-article/) | Article material only: animating the `incident-response-swarm` pipeline as an architecture diagram with Systemap, with research notes and the diagram backup. | Markdown, JSON | [Trying Systemap: I Animated My Agent Pipeline Diagram](https://antonau.tech/posts/2026/12/animated-agent-pipeline-systemap/) |

Each project has its own README (or a docstring at the top of its scripts) with full setup and run instructions. The sections below are only a quick overview.

## Common themes

A few ideas come up again and again:

- **Small and local models are worth measuring.** SmolLM3-3B runs on a laptop. The questions are where it's good enough, and what a fine-tune or a retry loop adds.
- **The model proposes, code decides.** In the swarm and the ledger ingestor, the model parses and suggests. Typed schemas, pure policy functions and the database make the decisions that matter.
- **Limit what an agent can touch.** Tools are split into read-only and mutating sets, mutating actions need confirmation, and in the microVM project the agent has no network card at all.
- **Measure it.** Benchmarks are run on real hardware, raw logs are committed, and the articles separate what was checked hands-on from what was taken from documentation.

## Getting started

Clone the repo and work inside one project folder. They don't share code or dependencies.

```bash
git clone https://github.com/gophernaut/llm-learning.git
cd llm-learning/<project>
```

### Python projects

`vae-spam-detector`, `smollm3-local-support-agent`, `smollm3-go-finetuning-for-tests-generation`, `agent-ledger-ingestor`

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
```

Python 3.13 is what was used. PyTorch may need a platform-specific install (CPU, MPS or CUDA).

- `smollm3-local-support-agent` uses MLX and needs an **Apple Silicon Mac**.
- `smollm3-go-finetuning-for-tests-generation` trains on a **CUDA GPU** (a Colab T4 is enough; use `colab_smollm3_go_sft.ipynb`). On a Mac only the `--profile smoke` pipeline check runs. Evaluating generated tests also needs **Go** installed.
- `agent-ledger-ingestor` runs fully offline by default. Pass `--backend openai` with `OPENAI_API_KEY` to use a real model.

### Go projects

`incident-response-swarm`, `agents-micro-vm`

Go 1.26 (see each `go.mod`).

- `incident-response-swarm` needs `OPENAI_API_KEY` or `GOOGLE_API_KEY` to run the agents, but `go test ./...` works without one.
- `agents-micro-vm` needs **Linux with KVM** and Firecracker v1.16+. Use bare metal for numbers you want to trust; nested virtualization works for development. On macOS only the cross-compile and the egress proxy tests run.

## Repository layout

```
llm-learning/
├── vae-spam-detector/                          # unsupervised anomaly detection
├── smollm3-local-support-agent/                # local tool-calling agent on MLX
├── smollm3-go-finetuning-for-tests-generation/ # QLoRA fine-tune + go test eval
├── incident-response-swarm/                    # multi-agent triage with HITL
├── agents-micro-vm/                            # Firecracker sandbox per agent
├── agent-ledger-ingestor/                      # LMM parsing + deterministic engine
└── systemap-article/                           # article about animated diagrams
```

Project folders that have articles usually keep them in `article/` (or at the top of the folder), with a `post-hugo.md` version that has the blog's front matter.

## Notes

- Secrets are never committed. Projects that call a model API read keys from environment variables; `incident-response-swarm` has a `.env.local.example`.
- Virtual environments (`venv/`), caches and some draft files are git-ignored.
- Model names, library versions and benchmark numbers are from when each project was written. Check the project's README and the post's date before relying on them.
- Mock data (tax and FX rates in the ledger ingestor, the in-memory cluster in the swarm) is illustrative only.
