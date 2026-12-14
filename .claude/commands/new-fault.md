---
description: Scaffold a new fault type the way the architecture requires
argument-hint: layer.name (e.g. model.kv_bitflip)
---

Add fault type **$ARGUMENTS**.

Read first: `AGENTS.md`, `docs/04-fault-catalog.md`, `src/llm_chaos/faults/README.md`, the README of the layer folder, `src/llm_chaos/control/README.md`, `src/llm_chaos/safety/README.md`. For engine faults, also read `src/llm_chaos/integrations/vllm/README.md` and the LC-005 spike note.

Plan (wait for my approval before writing code):

1. A params model in `src/llm_chaos/faults/<layer>/params.py`: pure Pydantic, `extra="forbid"`, camelCase aliases, a docstring per field.
2. An executor in `src/llm_chaos/faults/<layer>/<name>.py` that implements the Fault contract: `validate`, `inject` (with an undo log if reversible), idempotent `recover`, `status` with details. Heavy imports go inside functions only.
3. Registration: a `FaultTypeInfo` in the layer's `FAULT_TYPES` (in `params.py`) with its injector kind, `requires`, `reversible`, `max_ttl` and `executor="module:Class"`; the executor class sets `info` to that record.
4. Tests: params validation; executor logic on CPU arrays where possible; recover called twice; recover after a failed inject; seeded determinism. GPU parts are marked `@pytest.mark.gpu`.
5. Docs: an overview row and a fault card in `docs/04-fault-catalog.md`, the layer README table, and an example in `experiments/`.

Never run the fault yourself.
