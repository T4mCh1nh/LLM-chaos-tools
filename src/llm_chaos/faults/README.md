# `llm_chaos.faults`: fault model, registry and implementations

> Status: not implemented · Cards: LC-011 (base + registry), then one card per fault · Contract doc: [docs/04-fault-catalog.md](../../../docs/04-fault-catalog.md)

## Purpose

This package defines what a fault *is* (its params, capabilities, lifecycle) and holds the implementation of each fault type. Execution always happens inside an **injector** process (proxy, node agent or engine plugin). The control plane only uses the pure parts of this package.

## Layout

```text
faults/
  base.py          # Fault ABC, FaultContext, FaultHandle, Capability enum, FaultState
  registry.py      # type name -> (params model, executor factory, metadata); entry point group "llm_chaos.faults"
  bits.py          # dtype-aware bit-flip helpers (pure numpy; torch adapter lives in model/)
  api/             # api.*   -> executed by proxy
  infra/           # infra.* -> executed by node_agent or k8s
  gpu/             # gpu.*   -> executed by node_agent
  model/           # model.* -> executed by integrations/vllm (torch, lazy import)
  comm/            # comm.*  -> executed by integrations/vllm (torch, lazy import)
```

Every layer folder follows the same split:

- `params.py`: **pure** Pydantic param models, importable by the control plane for spec validation.
- `<fault_name>.py`: the executor, which may import heavy dependencies **inside functions** only.

## The Fault contract

```text
class Fault(ABC):
    type_name: ClassVar[str]                # "model.kv_bitflip"
    params_model: ClassVar[type[BaseModel]]
    requires: ClassVar[frozenset[Capability]]   # e.g. {ENGINE_PLUGIN, GPU}
    reversible: ClassVar[bool]              # True => recover() restores the exact prior state
    max_ttl: ClassVar[timedelta]

    def validate(self, ctx) -> None          # cheap pre-checks against the live target; raise FaultRejected
    def inject(self, ctx) -> FaultHandle     # apply; record an undo log if reversible
    def recover(self, handle) -> None        # IDEMPOTENT; safe to call twice and after a partial inject
    def status(self, handle) -> FaultStatus  # active/recovered + details (e.g. elements flipped)
```

## Rules

1. `recover()` is idempotent and also works after a failed or partial `inject()`.
2. Reversible faults keep an **undo log** (index → original bytes) and restore it bit-exactly.
3. Every random choice uses `ctx.rng` (seeded). Record the chosen targets in `status().details` so that a run can be replayed.
4. When no fault is active, executors add **no work** to the hot path (that is, no per-token checks).
5. Adding a fault: use `/new-fault layer.name`, then add a card in `docs/04-fault-catalog.md` and an example in `experiments/`.

## Tests

`tests/unit/faults/`: registry, param validation, and the bit helpers for every dtype. Executors that need a GPU are tested in `tests/gpu/`.
