# AGENTS.md: instructions for AI coding agents

> These are the canonical instructions for every AI assistant that works in this repository (Claude Code, Cursor, Copilot, Codex, Gemini, …). Tool-specific files (`CLAUDE.md`, `.cursor/rules/`, `.github/copilot-instructions.md`) only add to this file. **If they conflict, this file wins.**

## 1. The project in one paragraph

LLM-Chaos is a Python toolkit for chaos engineering on LLM serving stacks, starting with vLLM. It injects faults at five layers: API, infrastructure, GPU, model state (weights, KV cache, prefix cache) and multi-GPU communication. It then runs **canary probes** that catch *silent* failures, meaning requests that still return HTTP 200 at normal latency but produce wrong output. It is a capstone project, built by one developer, that aims to become a real open-source tool, so code quality, safety and documentation count as much as features.

## 2. Current status

The project has not been implemented yet. The repository holds the structure, the specs and the module READMEs. **Do not invent scope.** Every change must map to a task card `LC-xxx` in `docs/09-backlog.md`. If a request has no card, ask the human to create or approve one first. Typo-level fixes are the exception.

## 3. Read before you write code

1. `docs/03-architecture.md`: components, the Fault Control Protocol (FCP), layering rules and metric names.
2. `src/llm_chaos/<package>/README.md` for every package you touch. That README is the module's contract.
3. Your task card in `docs/09-backlog.md`: goal, files, acceptance criteria.
4. The domain doc for your area. Faults: `docs/04-fault-catalog.md`. Canary: `docs/05-canary-detection.md`. Spec: `docs/06-experiment-spec.md`.
5. Related ADRs in `docs/adr/` and spike notes in `docs/spikes/`.

## 4. Repository map

```text
src/llm_chaos/
  spec/            pure Pydantic models for experiments, faults and probes; YAML loader; JSON Schema
  faults/          Fault base class, registry, capability model
    api/ infra/ gpu/ model/ comm/   one folder per layer: params.py (pure) + executor code
  control/         Fault Control Protocol: schemas, FastAPI server factory, async client
  safety/          TTL leases, dead-man switch, lab guard, panic, audit log
  orchestrator/    experiment runner: steady state → inject → observe → recover → verify
  proxy/           OpenAI-compatible gateway proxy; executes api.* faults
  node_agent/      privileged host agent; executes infra.* and gpu.* faults
  integrations/vllm/  vLLM worker extension running inside the GPU workers (ADR-0006); executes model.* and comm.* faults
  canary/          probes, golden sets, comparators, detectors, scheduler, service
  loadgen/         traffic generator for experiments
  observability/   metrics registry, logging, event bus, Grafana annotations
  k8s/             Kubernetes actuator and target discovery
  report/          run report (HTML + JSON)
  cli/             Typer app; the only place that wires everything together
tests/{unit,integration,gpu,k8s}/
experiments/       example experiment specs (YAML)
canary-sets/       golden probe sets (JSONL)
deploy/            docker, compose, k8s, prometheus, grafana
docs/              Markdown specs (source of truth); docs/site/ is GENERATED HTML
```

## 5. Commands

| Task | Command |
|---|---|
| Install the dev environment | `uv sync` |
| Lint and type-check | `make lint` |
| Format | `make fmt` |
| Unit and integration tests (CPU) | `make test` |
| Coverage gates (ADR-0007) | `make coverage` |
| Timing tests (NFR-03 overhead; Linux lab box, not CI) | `make test-slow` |
| GPU tests (needs GPU + vLLM, run by a human) | `make test-gpu` |
| Build the HTML docs | `make docs` |
| Check that the HTML docs are up to date and citations match `docs/references.bib` | `make docs-check` |
| Local stack | `make stack-up` / `make stack-down` |

The product targets Linux, because vLLM has no native Windows support. Develop in WSL2 or on the Linux GPU box. The docs and the pure-Python modules work anywhere.

## 6. Tech stack (fixed; change it only through an ADR)

Python ≥ 3.11 (3.12 recommended) · uv · Pydantic v2 · Typer + Rich · FastAPI + uvicorn · httpx (async) · prometheus-client · PyYAML · numpy · pytest (+ pytest-asyncio, respx, pytest-cov: ADR-0007) · ruff · mypy (strict) · kubernetes client (optional extra) · torch and vLLM **only** inside the engine image.

## 7. Coding conventions

- Type hints everywhere. `mypy --strict` must pass for `src/llm_chaos`; it is relaxed for `integrations/`.
- Any structured value that crosses a module or process boundary is a Pydantic model. No raw `dict` in public signatures.
- Network code uses async I/O (`httpx.AsyncClient`, FastAPI). No blocking calls inside `async def`.
- Heavy or optional dependencies (`torch`, `vllm`, `kubernetes`) are imported **lazily, inside functions**, and only in the modules allowed to use them (see §8).
- Errors are subclasses of `LLMChaosError` from `llm_chaos/errors.py` (base class created by LC-013, extended by LC-011). Never write `except Exception: pass`.
- Logging goes through `logging.getLogger(__name__)` with structured `extra={...}`. Only the CLI prints.
- Randomness comes from a `numpy.random.Generator` or a seed passed in by the caller. Never use global random state.
- Durations are `datetime.timedelta` internally; YAML accepts `500ms`, `30s`, `5m`, `1h`.
- Naming: fault types are `layer.snake_name` (e.g. `model.kv_bitflip`), probe kinds are `snake_case`, metrics are `llmchaos_*`.
- Public classes and functions get Google-style docstrings. Comments explain *why*, not *what*.
- Keep files under about 400 lines and split them by responsibility.

## 8. Architecture rules (hard constraints)

1. The control plane (`orchestrator`, `cli`, `canary`, `report`) never imports torch or vllm and never touches GPU memory. Every injection goes through **FCP** to an injector (`proxy`, `node_agent`, `integrations/vllm`) or through `k8s`.
2. Every fault subclasses the base in `faults/base.py`. Its params are a Pydantic model in `faults/<layer>/params.py`, which stays pure. The executor code next to it may import heavy dependencies lazily. Register the fault in the registry and add its card to `docs/04-fault-catalog.md`.
3. Every injection has a **TTL lease**. Injectors recover on their own when the lease expires (dead-man switch). `recover()` must be **idempotent**. For a reversible fault it must restore the exact original state from an undo log.
4. Injectors refuse to act unless the **lab guard** passes: `LLMCHAOS_LAB_MODE=1` and the target listed in `LLMCHAOS_ALLOWED_TARGETS`. Never weaken this guard.
5. Canary verdicts judge **content**. They must not depend on the signals classic monitoring already uses (HTTP status, latency).
6. Everything random is seeded from the experiment spec, and the seed is written to the run directory.
7. A change to a contract (spec schema, FCP endpoint or payload, metric name, fault params, golden-set format) updates the matching doc **in the same change**.
8. Packages depend on each other only in the directions of the layering table in `docs/03-architecture.md` (section "Layering rules"). No import cycles.

## 9. Safety rules for agents (non-negotiable)

- Do **not** run fault injections, `nvidia-smi -pl/-lgc/-rgc`, `tc`, `kill`, `kubectl delete`, `docker rm` or anything that needs privileges. Write the code and the tests; the human runs the command.
- Never point code, tests or examples at any host other than localhost or the lab hosts listed in `.env`.
- Never commit secrets (`.env`, `HF_TOKEN`), model weights or datasets over 1 MB. Run outputs go in `runs/`, which git ignores.
- Never make a test pass by weakening or deleting its assertions. If a test is wrong, explain why.
- Never edit `docs/site/` by hand; it is generated.
- When you rely on a vLLM internal (a class, attribute or hook), cite the file and the vLLM version you read it in, both in a code comment and in the PR. If you are not sure it exists, say so and propose a spike instead of guessing.

## 10. Testing

- `tests/unit/`: pure and fast, with no network and no GPU. Every new module needs unit tests.
- `tests/integration/`: local processes only (FastAPI apps through the ASGI transport, a fake engine), no GPU.
- `tests/gpu/`: marked `@pytest.mark.gpu`, uses a real vLLM. Humans run these on the GPU box; CI does not.
- `tests/k8s/`: marked `@pytest.mark.k8s`.
- Proxy, canary and orchestrator tests use a **fake engine** (an OpenAI-compatible stub). Unit tests never call a real LLM.
- Bit-flip logic must be unit-tested on CPU arrays for every supported dtype (fp32, fp16, bf16, and fp8 once supported).

## 11. Workflow for a task

1. Read the §3 material. Restate the goal and the acceptance criteria of `LC-xxx` in your own words.
2. Propose a plan: files to add or change, public interfaces, tests. For cards tagged `[design]`, **stop and wait for human approval**.
3. Implement in small vertical slices and run `make lint test` after each one.
4. Update the docs and READMEs the card lists, then run `make docs`.
5. Report what changed, how you verified it, open questions, and follow-ups as proposed new cards.

Branch: `feat/LC-xxx-short-name`. Commit message: `LC-xxx: imperative summary`. PRs use `.github/pull_request_template.md`.

## 12. Definition of Done

- [ ] The card's acceptance criteria are met and demonstrated (a test or command output)
- [ ] `make lint` and `make test` pass, and new code has tests
- [ ] Contracts and docs are updated, `make docs` has been run, and an ADR exists if a decision was made
- [ ] Every TODO carries a card ID: `TODO(LC-xxx): ...`
- [ ] The safety rules hold (TTL, lab guard, idempotent recover)
- [ ] The human owner has reviewed the change (there is no second reviewer: see CONTRIBUTING.md)

## 13. When unsure

Ask one focused question, or write a spike note in `docs/spikes/` (template in its README), rather than guessing. Prefer boring, explicit code over clever code.
