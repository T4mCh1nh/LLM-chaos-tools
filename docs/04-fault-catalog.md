**English** | [Tiếng Việt](vi/04-fault-catalog.md)

# 04 · Fault catalog

Every fault has an ID (`F-<LAYER>-nn`), a type name used in specs (`layer.name`), an injector that executes it, and a priority. **Loud** means classic monitoring (errors, latency, health checks) is expected to notice. **Silent** means it is not.

## Overview

| ID | Type | Injector | Simulates | Expected | Priority | Card |
|---|---|---|---|---|---|---|
| F-API-01 | `api.latency` | proxy | slow gateway or network | loud | Must | LC-016 |
| F-API-02 | `api.error` | proxy | 5xx/429 from upstream | loud | Must | LC-016 |
| F-API-03 | `api.stream_cut` | proxy | SSE stream dropped or stalled mid-generation | loud-ish | Should | LC-016 |
| F-API-04 | `api.request_mutation` | proxy | misconfigured gateway: wrong sampling params, dropped system prompt, wrong model or LoRA name | **silent** | Should | LC-036 |
| F-INF-01 | `infra.process_kill` | node agent | engine crash or OOM kill | loud | Must | LC-022 |
| F-INF-02 | `infra.process_pause` | node agent | engine hang (SIGSTOP) | loud | Should | LC-022 |
| F-INF-03 | `infra.network` | node agent (tc) | packet delay, loss or reordering | loud | Should | LC-041 |
| F-INF-04 | `infra.pod_kill` | k8s actuator | pod eviction or node loss | loud | Should | LC-041 |
| F-GPU-01 | `gpu.compute_hog` | node agent | noisy neighbour on a shared GPU | loud (latency) | Must | LC-022 |
| F-GPU-02 | `gpu.memory_pressure` | node agent | foreign VRAM allocation | loud on restart | Should | LC-022 |
| F-GPU-03 | `gpu.throttle` | node agent | thermal or power throttling | loud (latency) | Should | LC-043 |
| F-MDL-01 | `model.weight_bitflip` | engine plugin | SDC or bit flip in weight memory | **silent** | Must | LC-031 |
| F-MDL-02 | `model.kv_bitflip` | engine plugin | soft error in the KV cache of in-flight requests | **silent** | Must | LC-032 |
| F-MDL-03 | `model.prefix_cache_corrupt` | engine plugin | corrupted *shared* prefix-cache blocks | **silent, persistent, shared** | Must | LC-033 |
| F-MDL-04 | `model.activation_noise` | engine plugin (eager) | faulty compute unit or kernel bug | silent | Could | n/a |
| F-COM-01 | `comm.straggler` | engine plugin | slow rank or link in TP | loud (latency) | Should | LC-042 |
| F-COM-02 | `comm.allreduce_delay` | engine plugin (eager) | slow NCCL collective | loud (latency) | Should | LC-042 |
| F-COM-03 | `comm.allreduce_corrupt` | engine plugin (eager) | corrupted collective result on one rank | silent | Could | n/a |

## Shared parameter vocabulary

| Param | Type | Used by | Meaning |
|---|---|---|---|
| `probability` | float 0–1 | api, comm | chance that a request or step is affected |
| `excludeCanary` / `targetRequests` | bool / enum | api, model | keep canary traffic out (`excludeCanary: true`) or target only canary or non-canary requests (`any`, `canary`, `non_canary`) |
| `bit` | enum or int | model, comm | `sign`, `exponent_msb`, `exponent`, `mantissa`, `random`, or an explicit bit index |
| `layers` | list[int] or `all` | model | decoder layer indices |
| `ranks` | list[int] or `all` | model, comm | TP ranks |
| `mode` | `once` or `periodic` | model | single shot, or repeated every `interval` |
| `ttl` | duration | all (top-level) | lease length. Capped by the fault's `max_ttl` |

The params models live in `src/llm_chaos/faults/<layer>/params.py` (LC-011) and are the exact reference: every field is camelCase in YAML, and unknown fields are errors. Durations are written `500ms`, `30s`, `5m`, `1h`.

**API selector.** Every `api.*` fault also takes `probability` (default 1), `path` (a glob over the request path), `model` (the `model` field of the JSON body), `headerMatch` (header → value, all must match; names are case-insensitive) and `excludeCanary` (default false). The probability draw uses the fault's seeded generator and happens only for requests that pass every other filter, so the affected requests are reproducible for a given seed and request order. When several faults match one request, `api.error` answers first; otherwise delays add up.

**Lease caps (`max_ttl`).** 30 minutes by default; 10 minutes for `infra.process_kill`, `infra.process_pause` and `infra.pod_kill`, because a stalled or missing engine is the most disruptive state to leave behind.

### Dtype-aware bit positions

| dtype | sign | exponent bits | mantissa bits | `exponent_msb` |
|---|---|---|---|---|
| fp32 | 31 | 30–23 | 22–0 | 30 |
| fp16 | 15 | 14–10 | 9–0 | 14 |
| bf16 | 15 | 14–7 | 6–0 | 14 |
| fp8 e4m3 (KV cache, if enabled) | 7 | 6–3 | 2–0 | 6 |

Flipping `exponent_msb` usually produces huge or tiny values, often NaN or Inf downstream, and is the most damaging. Mantissa flips are often masked. That contrast is the core of the sensitivity study (RQ4).

## Fault cards

### F-API-01 · `api.latency`

- **Mechanism:** the proxy sleeps `delay ± jitter` (uniform, never below 0, drawn from the fault's seeded generator) before forwarding, or between SSE events when `where: between_chunks` is set. With `between_chunks`, responses that are not SSE streams are not delayed, and the bytes are unchanged.
- **Params:** `delay`, `jitter`, `where` (`before_upstream`, `between_chunks`), plus the API selector.
- **Symptoms:** higher TTFT and end-to-end latency, with correct content.
- **Expected detection:** SLO alerts. The canary must **not** raise a content alarm, which makes this fault the false-positive control.
- **Recovery:** stop delaying. Reversible.

### F-API-02 · `api.error`

- **Mechanism:** the proxy answers `status` without calling upstream, with probability `p`. The default body is an OpenAI-style error (`{"error": {"message", "type", "code"}}`); `body` replaces it with plain text. `retryAfter` sets `Retry-After` in whole seconds, rounded up.
- **Params:** `status` (429, 500, 502, 503 or 504; default 503), `body`, `retryAfter`, plus the API selector.
- **Expected detection:** error-rate alerts. Canary probes record `outcome=error` (not `fail`).

### F-API-03 · `api.stream_cut`

- **Mechanism:** forward `afterChunks` SSE events (complete `data:` events, not TCP reads), then end the response unfinished, so the client sees a truncated stream (`cut`), or first hold the connection open, sending nothing, until the fault is recovered or the client leaves (`stall`). Only SSE responses are affected; the proxy asks upstream for an uncompressed stream while the fault matches a request.
- **Params:** `afterChunks` (default 1), `mode` (cut, stall), plus the API selector.
- **Symptoms:** truncated answers. Clients may treat them as complete, which makes this fault *partly* silent.

### F-API-04 · `api.request_mutation`

- **Mechanism:** the proxy rewrites requests: `temperature` override, system prompt dropped or truncated, `model` swapped, `max_tokens` clamped.
- **Params:** `set` (field → value, e.g. `temperature`, `model`, `max_tokens`), `dropSystemPrompt`, `truncateSystemPrompt` (characters of the system message to keep), plus the API selector. At least one mutation is required; `dropSystemPrompt` and `truncateSystemPrompt` are exclusive.
- **Why it matters:** it is the most common silent failure in real deployments (configuration drift) and is easy to reproduce.
- **Expected detection:** golden probes through the proxy. Measure the case where canaries bypass the gateway (`via: engine`) as a negative control.

### F-INF-01 · `infra.process_kill`

- **Mechanism:** SIGKILL (or SIGTERM) to the engine process or container.
- **Params:** `target` (exactly one of `pid`, `container`, `match`; PID 1 is refused), `signal` (`SIGKILL` default, or `SIGTERM`).
- **Expected detection:** health check and errors. Measure time-to-recover, model reload included.
- **Safety:** irreversible by nature, so recovery means waiting for the supervisor (compose restart policy or k8s) to restart the engine. `verify` must be long enough.

### F-INF-02 · `infra.process_pause`

- **Mechanism:** SIGSTOP, then SIGCONT on recover.
- **Symptoms:** a total stall. Requests time out at the proxy.
- **Safety:** the lease guarantees SIGCONT, and the state file records paused PIDs.

### F-INF-03 · `infra.network`

- **Mechanism:** `tc qdisc add dev <iface> root netem delay … loss …` inside the target network namespace.
- **Params:** `target`, `interface` (default `eth0`), `delay`, `jitter`, `loss`, `reorder`, `direction` (egress). At least one of `delay`, `loss`, `reorder`; `jitter` and `reorder` need a `delay`.
- **Safety:** the original qdisc is saved to the state file and restored on recovery, even after an agent restart.

### F-INF-04 · `infra.pod_kill`

- **Mechanism:** delete pods matching `targets.k8s.selector` in an allowed namespace.
- **Params:** `count` (default 1), `gracePeriod`, `force`.
- **Expected detection:** readiness or availability alerts.

### F-GPU-01 · `gpu.compute_hog`

- **Mechanism:** a subprocess runs a matmul loop on the target GPU with duty cycle `utilization`.
- **Params:** `gpu` (default 0), `utilization` (0–1, default 1), `matrixSize` (default 4096).
- **Symptoms:** throughput drops and latency rises. Content stays correct.

### F-GPU-02 · `gpu.memory_pressure`

- **Mechanism:** allocate `bytes` or `fraction` of the free VRAM in a separate process.
- **Params:** `gpu`, and exactly one of `bytes`, `fraction`.
- **Note:** vLLM pre-allocates its KV pool at start-up, so the effect shows mostly on engine restart or scale-up (OOM). Document the observed behaviour. It is a valid finding.

### F-GPU-03 · `gpu.throttle`

- **Mechanism:** `nvidia-smi -lgc <min,max>` to lock clocks, or `-pl <watts>` to set a power limit. Recovery uses `-rgc` and the original power limit.
- **Params:** `gpu`, `clocks` (`{min, max}` in MHz), `powerLimitWatts`; at least one of the last two.
- **Requires:** root on bare metal, and GPU and driver support. LC-007 checks this.
- **Safety:** persist the original clocks and power limit before changing them, and restore on recovery or agent start-up.

### F-MDL-01 · `model.weight_bitflip`

- **Mechanism:** at a safe point, pick `elements` indices in `parameter` (exact name or glob) using the seeded RNG and XOR bit `bit`. Store the original bits in the undo log.
- **Params:** `parameter` (exact name or glob), `elements` (default 1), `bit` (default `exponent_msb`), `ranks` (default `all`).
- **Symptoms:** depend on location and bit: subtle drift, wrong facts or arithmetic, language switching, repetition, garbage.
- **Persistence:** until recovery. Recovery restores the bits exactly, and a test checks a checksum before and after.
- **Expected detection:** C-02 logprob fingerprint (very sensitive) and C-01 golden.
- **Notes:** with TP, each rank holds a shard, so `ranks` selects which shard. Quantized weights are out of scope for v1, and the executor rejects them.

### F-MDL-02 · `model.kv_bitflip`

- **Mechanism:** at a safe point, choose `blocks.count` blocks owned by running requests (filtered by `targetRequests`), then flip `elementsPerBlock` elements in K, V or both of `layers`.
- **Params:** `layers`, `tensor` (k, v, both), `blocks` (exactly one of `count`, `ids`), `elementsPerBlock`, `bit`, `targetRequests`, `mode`, `interval` (required with `periodic`, refused with `once`).
- **Persistence:** transient. It affects only the requests that own the blocks, until they finish. (A block that later becomes a cached prefix block falls under F-MDL-03.)
- **Key research point:** a canary sees this fault only if a canary request owns a corrupted block. Detection probability scales with the canary's share of KV blocks. RQ2 measures this with `targetRequests: any` versus `canary`.
- **Open question for LC-005:** how to map requests to blocks inside the worker at a safe point.

### F-MDL-03 · `model.prefix_cache_corrupt`

- **Mechanism:**
  1. The plugin watches for a request whose prompt tokens start with the tokenized `prefixFile` (or `prefixTokens`).
  2. When that request's prefill completes, the plugin corrupts the first `blocks.first` full blocks of the prefix (all or selected `layers`).
  3. The corrupted blocks stay in the prefix cache, and every later request with the same prefix reuses them.
- **Params:** exactly one of `prefixFile`, `prefixTokens`; `blocks` (`first: n`, default 1), `elementsPerBlock`, `bit`, `layers`, `plant` (`next_request` or `send_seed_request`).
- **Symptoms:** *all* conversations that use the system prompt degrade. HTTP 200, normal latency, normal GPU metrics.
- **Recovery:** release the fault, then `POST /reset_prefix_cache` (needs `VLLM_SERVER_DEV_MODE=1`, lab only). Retry until the engine is idle if the reset is refused.
- **Expected detection:** C-03 prefix differential: the same prompt with a shared-cache hit versus a `cache_salt`-forced fresh computation. Divergence means the cache is corrupted.
- **Demo centrepiece.**

### F-MDL-04 · `model.activation_noise` (Could)

- **Mechanism:** a forward hook adds noise or flips bits in the activations of selected modules. Requires `--enforce-eager`.
- **Params:** `modules` (glob), `kind` (`gaussian` or `bitflip`), `std`, `bit`, `probability`.

### F-COM-01 · `comm.straggler`

- **Mechanism:** rank(s) `ranks` sleep `delay` before each step with `probability`. The other ranks wait at the next collective.
- **Works with CUDA graphs:** yes, because the delay happens at the step boundary.
- **Expected detection:** latency SLO. The content stays correct, so this fault is also a false-positive control for the canary.

### F-COM-02 · `comm.allreduce_delay`

- **Mechanism:** wrap the TP all-reduce function and delay it on selected ranks. Requires `--enforce-eager`.
- **Params:** `ranks`, `delay`, `probability`.

### F-COM-03 · `comm.allreduce_corrupt` (Could)

- **Mechanism:** flip bits in the all-reduce output on one rank, so the ranks diverge. Requires `--enforce-eager`.
- **Params:** `ranks`, `elements`, `bit`, `probability`.

## Adding a fault

1. Run `/new-fault layer.name` (Claude Code) or follow prompt P-05 in the [prompt library](vibe/prompt-library.md).
2. Add a row to the overview table and a card here.
3. Add an example in `experiments/`.
4. Write tests: params validation (unit), executor behaviour (unit with CPU arrays where possible, otherwise GPU), idempotent recovery.
