# `llm_chaos.faults`: fault model, registry and implementations

> Status: base, registry, bit helpers and every params model implemented (LC-011); executors come with one card per fault (done: `api.latency`, `api.error`, `api.stream_cut`, LC-016) · Cards: LC-011, then one card per fault · Contract doc: [docs/04-fault-catalog.md](../../../docs/04-fault-catalog.md)

## Purpose

This package defines what a fault *is* (its params, capabilities, lifecycle) and holds the implementation of each fault type. Execution always happens inside an **injector** process (proxy, node agent or engine plugin). The control plane only uses the pure parts of this package.

## Layout

```text
faults/
  base.py          # Fault ABC, FaultTypeInfo, FaultParams, FaultContext, FaultHandle, FaultStatus,
                   # Injector, Capability, Priority, FaultState, seeded_rng
  common.py        # shared param types: Probability, BitName/BitSpec, layer and rank selections, TargetRequests
  registry.py      # FaultRegistry: type name -> FaultTypeInfo; lazy executor import; entry point group "llm_chaos.faults"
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
- `api/` is the exception: its three executors are thin (they add a rule to the proxy and remove it), so they share `executors.py`, and `rules.py` holds what a rule does to a request. The proxy passes its rule table as `FaultContext.runtime`.

## The Fault contract

A fault type is a `FaultTypeInfo` (pure metadata) plus a `Fault` subclass (the executor):

```text
FaultTypeInfo(                                   # frozen dataclass, built in <layer>/params.py
    type_name="model.kv_bitflip", catalog_id="F-MDL-02",
    params_model=KvBitflipParams,                # subclass of FaultParams: camelCase aliases, extra="forbid", frozen
    injector=Injector.ENGINE,                    # proxy | node | engine | k8s
    summary=..., priority=Priority.MUST,
    requires=frozenset({Capability.GPU}),        # what the injector must report
    reversible=False,                            # True => recover() restores the exact prior state
    max_ttl=timedelta(minutes=30),               # lease cap (DEFAULT_MAX_TTL)
    executor="llm_chaos.faults.model.kv_bitflip:KvBitflip",   # "module:Class", None until its card is done
    card="LC-032")

class Fault(ABC, Generic[P]):
    info: ClassVar[FaultTypeInfo]
    def __init__(self, params: P, ctx: FaultContext)   # ctx: fault_id, seed, rng, experiment, runtime
    def validate(self) -> None                   # cheap pre-checks; raise FaultRejectedError, change nothing
    def inject(self, handle: FaultHandle) -> None    # record undo in handle.undo BEFORE each change
    def recover(self, handle: FaultHandle) -> None   # IDEMPOTENT; works after a failed or partial inject
    def status(self, handle: FaultHandle) -> FaultStatus   # default: active/recovered + handle.details
```

The injector creates the `FaultHandle` before calling `inject`, so a partial injection can always be undone. `ctx.rng` is `seeded_rng(seed, fault_id)`: the same seed replays the same choices, and two faults of one experiment draw different numbers. `ctx.runtime` is the injector's handle on its target (the vLLM worker in the engine plugin); the control plane never sets it.

## Registry

`default_registry()` holds the 18 catalog types (`builtin_fault_types()`) plus every plugin found under the `llm_chaos.faults` entry-point group. An entry point names a `FaultTypeInfo` or a list of them. A broken plugin, or one that reuses a registered name, is logged and skipped as a whole, so it can never replace a built-in type or stop recovery from working.

| Method | Behaviour |
|---|---|
| `get(type_name)` | the metadata, or `UnknownFaultTypeError` (lists the known types) |
| `validate_params(type_name, data)` | the params model instance, or a Pydantic `ValidationError` with field paths |
| `for_injector(injector)` | the types an injector kind executes |
| `load_executor(type_name)` | imports `info.executor` and checks it is a `Fault` whose `info` is this record. Only injectors call it, so the control plane never imports torch |

## Bit helpers

`bits.py` flips bits through an unsigned-integer view of the data, so flips and restores never round through float arithmetic. Formats: `fp32` and `fp16` (inferred from the numpy dtype), `bf16` (passed as `uint16` storage) and `fp8_e4m3` (passed as `uint8`). The bit is a `BitName` (`sign`, `exponent_msb`, `exponent`, `mantissa`, `random`) or an explicit index.

| Function | Behaviour |
|---|---|
| `flip_bits(array, indices, bit, fmt=, rng=)` | XOR one bit per listed element, in place; returns a `FlipRecord` with the original bits |
| `flip_random(array, count, bit, rng, fmt=)` | the same on `count` distinct seeded positions |
| `restore(array, record)` | writes the original bits back; idempotent and exact, NaN payloads included |
| `resolve_bits`, `choose_indices`, `bit_view`, `format_of` | the building blocks |

The array must be C-contiguous and writeable, otherwise a write could miss the real storage. Errors are `FaultError`.

## Rules

1. `recover()` is idempotent and also works after a failed or partial `inject()`.
2. Reversible faults keep an **undo log** (index → original bytes) and restore it bit-exactly.
3. Every random choice uses `ctx.rng` (seeded). Record the chosen targets in `status().details` so that a run can be replayed.
4. When no fault is active, executors add **no work** to the hot path (that is, no per-token checks).
5. Adding a fault: use `/new-fault layer.name`, then add a card in `docs/04-fault-catalog.md` and an example in `experiments/`.

## Tests

`tests/unit/faults/`: registry (catalog coverage against docs/04, plugin discovery with a dummy package, lazy executors), every params model, the executor contract on a CPU array fault, and the bit helpers for every format with seeded random arrays. Executors that need a GPU are tested in `tests/gpu/`.
