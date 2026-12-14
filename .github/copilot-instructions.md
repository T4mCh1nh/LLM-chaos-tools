# Copilot instructions: LLM-Chaos

The canonical rules are in `AGENTS.md` at the repository root. Read and follow them. Summary:

- **Project:** a Python toolkit for chaos engineering on LLM serving (vLLM). Faults at five layers (api, infra, gpu, model, comm) plus canary probes that detect *silent* wrong outputs.
- **Status:** pre-implementation. Work only on task cards `LC-xxx` from `docs/09-backlog.md`. The module contracts are in `src/llm_chaos/<package>/README.md`.
- **Stack:** Python 3.11+, uv, Pydantic v2, Typer, FastAPI, httpx (async), prometheus-client, numpy, pytest, ruff, mypy strict. torch and vllm only inside `integrations/vllm` and the `faults/model|comm` executors, imported lazily.
- **Architecture rules:**
  - the control plane never imports torch or vllm;
  - every injection goes through the Fault Control Protocol (FCP);
  - every fault has a TTL lease, an idempotent `recover()` and an exact undo for reversible faults;
  - injectors honour the lab guard;
  - canary verdicts are content-based;
  - all randomness is seeded;
  - contract changes update the docs in the same PR;
  - follow the layering table in `docs/03-architecture.md`.
- **Safety:** never run fault injections or privileged commands (`nvidia-smi -pl/-lgc`, `tc`, `kill`, `kubectl delete`). Never target non-lab hosts. Never commit secrets or weights. Never weaken tests. Never edit `docs/site/`.
- **Tests:** unit tests (pure), integration tests (fake engine, ASGI), `@pytest.mark.gpu` for real vLLM (run by humans).
- **Style:** type hints everywhere, Pydantic models across boundaries, `logging` not `print`, Google-style docstrings, files under about 400 lines.
- **Done means:** the acceptance criteria are demonstrated, `make lint test` passes, the docs are updated (`make docs`), and a human reviews it.
