**English** | [Tiếng Việt](vi/03-architecture.md)

# 03 · Architecture

This document is the **contract** between packages. If code and this document disagree, fix one of them in the same PR.

## System context

```mermaid
flowchart LR
  subgraph CP["Control plane (no GPU, no torch)"]
    CLI["llmchaos CLI"] --> ORCH["Orchestrator"]
    ORCH --> SAFE["Safety<br/>leases, guard, audit"]
    ORCH --> REP["Report"]
    ORCH --> LOAD["Load generator"]
    ORCH --> CAN["Canary<br/>(embedded or service)"]
  end
  subgraph DP["Serving stack under test"]
    PROXY["Gateway proxy<br/>api.* faults"] --> API["vLLM API server"]
    API --> CORE["vLLM engine core"]
    CORE --> W0["Worker rank 0<br/>+ engine plugin"]
    CORE --> W1["Worker rank 1<br/>+ engine plugin"]
    NODE["Node agent<br/>infra.* gpu.* faults"]
  end
  LOAD --> PROXY
  CAN --> PROXY
  ORCH -- "FCP" --> PROXY
  ORCH -- "FCP" --> NODE
  ORCH -- "FCP" --> W0
  ORCH -- "FCP" --> W1
  ORCH -- "k8s API" --> K8S[("Kubernetes")]
  PROM[("Prometheus")] --> GRAF["Grafana"]
  API -. "/metrics" .-> PROM
  CAN -. "/metrics" .-> PROM
  PROXY -. "/metrics" .-> PROM
  DCGM["DCGM exporter"] -. "/metrics" .-> PROM
  ORCH -. "annotations" .-> GRAF
```

## Components

| Component | Package | Process | Responsibility |
|---|---|---|---|
| CLI | `cli` | user shell | Entry point; wires packages together |
| Orchestrator | `orchestrator` | controller | Runs the experiment phases, heartbeats leases, evaluates hypotheses and abort conditions, writes the run directory |
| Safety | `safety` | every process | Lab guard, TTL leases, panic, audit, state files |
| Fault Control Protocol | `control` | every injector | One HTTP/JSON API to inject, inspect and recover faults |
| Gateway proxy | `proxy` | own service | OpenAI-compatible pass-through; executes `api.*` faults; classic gateway metrics |
| Node agent | `node_agent` | own service (privileged) | Executes `infra.*` and `gpu.*` faults on the host |
| Engine plugin | `integrations/vllm` | **inside each vLLM worker** | Executes `model.*` and `comm.*` faults at safe points |
| k8s actuator | `k8s` | controller | Pod kill, target discovery, namespace guard |
| Canary | `canary` | embedded in the controller, or a service | Probes, comparators, detectors, metrics |
| Load generator | `loadgen` | controller | Background traffic and reference capture |
| Observability | `observability` | every process | Metrics registry, logging, events, Grafana annotations |
| Report | `report` | controller | `summary.json` + `report.html` |

## Deployment views

### Local lab (Docker Compose, M0–M2)

```mermaid
flowchart TB
  subgraph HOST["GPU host (Linux / WSL2)"]
    subgraph DOCKER["docker compose: llmchaos-lab"]
      VLLM["vllm :8000<br/>(engine image: + plugin :9410+rank)"]
      PROM["prometheus :9090"]
      GRAF["grafana :3000"]
      DCGM["dcgm-exporter :9400"]
    end
    PROXYP["llmchaos proxy serve<br/>:8080 data, :9401 admin"]
    NODEP["llmchaos node-agent serve :9402"]
    CTRL["llmchaos run …<br/>:9501 metrics"]
    CANS["llmchaos canary serve :9500"]
  end
  CTRL --> PROXYP --> VLLM
  CANS --> PROXYP
```

### Kubernetes (k3s, M3+)

The namespace `llmchaos-lab` carries the label `llmchaos.dev/allowed=true`. It contains a Deployment for the engine (vLLM + plugin, GPU), a Deployment for the proxy, a Deployment for the canary service, a node-agent **DaemonSet** on GPU nodes, and ServiceMonitors for kube-prometheus-stack. The controller runs as a Job or from a laptop with a kubeconfig.

## Ports

| Port | Service | Notes |
|---|---|---|
| 8000 | vLLM OpenAI API + vLLM `/metrics` | |
| 8080 | llm-chaos proxy (data path) | clients and canary call this |
| 9401 | proxy admin: FCP + `/metrics` | |
| 9402 | node agent: FCP + `/metrics` | |
| 9410 + rank | engine plugin: FCP + `/metrics` | one per worker rank |
| 9500 | canary service: `/v1/canary/status` + `/metrics` | |
| 9501 | controller `/metrics` during a run | |
| 9090 / 3000 / 9400 | Prometheus / Grafana / DCGM exporter | |

## Fault Control Protocol (FCP) v0

Every injector serves this API. The orchestrator talks only FCP (and the k8s API for `infra.pod_kill`).

| Method | Path | Body → Response |
|---|---|---|
| GET | `/v1/healthz` | → `{"status":"ok","injector":"engine-plugin","version":"0.1.0","rank":0}` |
| GET | `/v1/capabilities` | → `{"faultTypes":["model.weight_bitflip",…],"features":{"cudaGraphs":true,"eager":false}}` |
| POST | `/v1/faults` | `InjectRequest` → `201 FaultRecord` (`200` if the same `id` already exists) |
| GET | `/v1/faults` | → `[FaultRecord]` |
| GET | `/v1/faults/{id}` | → `FaultRecord` |
| POST | `/v1/faults/{id}/lease` | `{"ttl":"60s"}` → `FaultRecord` |
| DELETE | `/v1/faults/{id}` | → `FaultRecord` with `state=recovered` (idempotent) |
| POST | `/v1/panic` | → `{"recovered":["…"],"failed":[]}` |
| GET | `/metrics` | → Prometheus text (`llmchaos_fault_*`) |

**InjectRequest**

```json
{
  "id": "kv-bitflip-silent/flip-kv/1",
  "type": "model.kv_bitflip",
  "params": {"layers": [8, 9], "tensor": "both", "blocks": {"count": 4}, "elementsPerBlock": 1,
             "bit": "exponent_msb", "targetRequests": "any", "mode": "periodic", "interval": "10s"},
  "ttl": "300s",
  "seed": 7,
  "experiment": "kv-bitflip-silent"
}
```

**FaultRecord**

```json
{
  "id": "kv-bitflip-silent/flip-kv/1",
  "type": "model.kv_bitflip",
  "state": "active",
  "injectedAt": "2027-02-01T10:31:00Z",
  "leaseExpiresAt": "2027-02-01T10:36:00Z",
  "recoveredAt": null,
  "recoveryReason": null,
  "details": {"flips": 8, "blocks": [112, 540, 77, 903], "layers": [8, 9]},
  "error": null
}
```

`state` follows the [fault lifecycle](#fault-lifecycle). `recoveryReason` is `delete`, `ttl` or `panic`. A fault id matches `[A-Za-z0-9][A-Za-z0-9._:/-]*` (at most 253 characters) and must not end in `/lease`; clients send it unescaped in the path.

**Errors** use RFC 7807 `application/problem+json`, with `type` = `https://llmchaos.dev/problems/<slug>`: 400 `invalid-request` (malformed body) or `fault-rejected` (invalid params, or the executor's pre-checks refused) · 401 `unauthorized` · 403 `guard-refused` · 404 `fault-not-found` · 409 `fault-conflict` (the id exists with a different request, or a lease renewal for a fault that is not active or whose lease expired) · 422 `unsupported-fault-type` · 500 `injection-failed` (state `failed`, recovery has been attempted) or `recovery-failed` (the injector retries it until it succeeds).

**Semantics**

- `POST` is idempotent on `id`. A retry with the same body returns `200` and the existing record; it never injects twice.
- The lease starts just before the fault is applied and is capped by the type's `max_ttl`. When it expires, the injector calls `recover()` on its own and records `reason=ttl`. A recovery that arrives while the fault is still being applied waits for it.
- `DELETE` on an already recovered fault returns `200` with the same record.
- Auth: `Authorization: Bearer $LLMCHAOS_FCP_TOKEN` on every route except `/v1/healthz` and `/metrics` (liveness probes and Prometheus). Bind address `127.0.0.1` by default.
- Stopping an injector recovers every fault it still holds (reason `panic`).

## Fault lifecycle

```mermaid
stateDiagram-v2
  [*] --> Requested
  Requested --> Rejected: params invalid / guard refused / unsupported
  Requested --> Injecting
  Injecting --> Active: applied
  Injecting --> Failed: error during apply
  Active --> Recovering: DELETE / lease expired / panic
  Failed --> Recovering: automatic best-effort recover
  Recovering --> Recovered
  Recovering --> Failed: recover error (alert + retry)
  Recovered --> [*]
  Rejected --> [*]
```

## Experiment sequence

```mermaid
sequenceDiagram
  autonumber
  actor U as Engineer
  participant C as Orchestrator
  participant K as Canary
  participant I as Injector (FCP)
  participant P as Prometheus
  U->>C: llmchaos run exp.yaml
  C->>C: validate spec, lab guard, resolve seed
  C->>I: GET /v1/healthz, /v1/capabilities
  C->>K: start probes + load
  C->>P: evaluate steady-state hypotheses
  alt steady state not met
    C-->>U: ABORTED (nothing injected)
  end
  C->>I: POST /v1/faults (ttl, seed)
  I-->>C: 201 FaultRecord(active)
  loop every evalInterval until duration ends
    C->>I: POST /v1/faults/{id}/lease (heartbeat)
    C->>K: read detector states
    C->>P: evaluate abort conditions
  end
  C->>I: DELETE /v1/faults/{id}
  I-->>C: FaultRecord(recovered)
  C->>C: recovery actions (e.g. reset_prefix_cache)
  C->>K: verify the canary returns to steady state
  C-->>U: summary + report.html
```

## Engine plugin design

The plugin hooks into vLLM through the **worker extension class** (`--worker-extension-cls`), whose `init_worker_extension(worker)` runs once in every GPU worker. Spike [LC-005](spikes/LC-005-vllm-internals.md) showed that the `vllm.general_plugins` entry point is not reliable for this at v0.35.0: under the default `fork` start method its `register()` is not re-run in the workers. That entry point now only checks the vLLM pin. Decision: [ADR-0006](adr/0006-engine-plugin-hook.md).

```mermaid
flowchart TB
  EXT["init_worker_extension(worker)<br/>once per GPU worker"] --> START["start FCP server thread<br/>port = base + rank"]
  START --> WRAP["wrap worker.execute_model<br/>(safe-point hook + block bookkeeping)"]
  FCP["FCP request"] --> QUEUE["command queue"]
  WRAP --> CHECK{"queue empty?"}
  CHECK -- yes --> STEP["run forward step"]
  CHECK -- no --> APPLY["apply/recover faults<br/>(torch ops on weights / KV blocks)"] --> STEP
```

Rules:

- **Safe point.** Faults are applied between steps on the worker's thread and are never concurrent with a running step or graph replay.
- **CUDA graphs.** Graph replay skips Python code inside the forward pass. Faults that live *inside* the forward pass (`comm.allreduce_*`, `model.activation_noise`) require `--enforce-eager`, and the executor rejects them otherwise. Faults applied at the step boundary (weights, KV, prefix, straggler) work with graphs.
- **Zero idle cost.** With no queued command, the hook costs one cheap check plus the request → block-id bookkeeping.
- **In place only.** Writes go to the existing storage on the current CUDA stream; tensors are never reallocated, and KV views are looked up at use time because the extensible KV cache rebuilds them.
- **Undo log.** Weight flips store `(param, flat_index, original_bits)` and restore bit-exactly.
- **Prefix targeting.** The plugin identifies the blocks of a request whose prompt starts with the target prefix (token match) at the step that completes its prefill, then corrupts those blocks. Later requests with the same prefix get cache hits on the poisoned blocks. Recovery is `POST /reset_prefix_cache` (vLLM dev mode, lab only) after the fault is released.

## Canary pipeline

```mermaid
flowchart TB
  SCHED["Scheduler<br/>interval, jitter, budget"] --> PROBE["Probe<br/>(kind C-01..C-05)"]
  PROBE -- "OpenAI request<br/>X-LLMChaos-Canary: 1" --> TARGET["proxy or engine"]
  TARGET --> PROBE
  PROBE --> CMP["Comparator<br/>exact / json / logprob distance"]
  CMP --> RES["ProbeResult<br/>ok, score, details"]
  RES --> SIG["Signals<br/>pass_ratio, logprob_drift,<br/>prefix_divergence, replica_disagreement"]
  SIG --> DET["Detectors<br/>threshold / EWMA / CUSUM"]
  DET --> OUT["Metrics + alerts + events"]
```

## Layering rules

Arrows mean "may import". Anything not listed is forbidden. `scripts/check_layers.py` (LC-001) encodes this table and runs in `make lint` and CI. **Change the table and the script in the same PR.**

| Package | May import (inside llm_chaos) | Heavy deps allowed |
|---|---|---|
| `spec` | `faults` (params and registry only) | n/a |
| `faults` (base, registry, `*/params.py`, `bits.py`) | (none) | numpy |
| `faults/model`, `faults/comm` executors | `faults` | torch (lazy) |
| `safety` | (none) | n/a |
| `observability` | (none) | prometheus_client, httpx |
| `control` | `faults`, `safety`, `observability` | fastapi, httpx |
| `proxy` | `control`, `safety`, `faults`, `observability` | fastapi, httpx |
| `node_agent` | `control`, `safety`, `faults`, `observability` | fastapi; torch only in the hog subprocess |
| `integrations/vllm` | `control`, `safety`, `faults`, `observability` | torch, vllm (lazy) |
| `canary` | `spec`, `observability` | httpx, numpy, fastapi (the canary service) |
| `loadgen` | `spec`, `observability` | httpx |
| `k8s` | `control`, `safety`, `faults` | kubernetes (lazy) |
| `report` | `spec`, `observability` | n/a |
| `orchestrator` | `spec`, `control`, `safety`, `canary`, `loadgen`, `observability`, `k8s`, `report` | n/a |
| `cli` | everything | n/a |

How the check reads the table:

- **Shared modules.** Every package may import `llm_chaos` itself, `llm_chaos.errors` (base class from LC-013, shared subclasses from LC-011) and `llm_chaos.durations` (the `Duration` type used by fault params, the spec and FCP, LC-011). These three import nothing from the other packages.
- **Heavy deps.** The restricted set is numpy, fastapi, httpx, prometheus_client, torch, vllm and kubernetes. "fastapi" covers its stack, so it also means starlette and uvicorn. "n/a" means none of the set. Other libraries (pydantic, PyYAML, Typer, Rich, the standard library) are allowed everywhere.
- **Lazy.** torch, vllm and kubernetes may only be imported inside a function body or under `if TYPE_CHECKING:`. An import at module level, in a class body, or in a module-level `if` or `try` counts as eager and fails.
- **Sub-packages.** The `faults/*/params.py` modules keep the `faults` row (numpy only), even inside `faults/model` and `faults/comm`. In `node_agent`, torch is allowed only in `node_agent.hog` (the module name is to be confirmed by LC-022).
- **New packages.** A package that is missing from the table fails the check until a row is added here and in the script.

## Metrics

Every llm-chaos process serves `/metrics` on its admin port. Names are stable contracts.

| Metric | Type | Labels | Emitted by |
|---|---|---|---|
| `llmchaos_fault_active` | gauge | `type`, `name`, `injector` | injectors |
| `llmchaos_fault_injections_total` | counter | `type`, `result` (ok, rejected, failed) | injectors |
| `llmchaos_fault_recoveries_total` | counter | `type`, `reason` (delete, ttl, panic) | injectors |
| `llmchaos_proxy_requests_total` | counter | `route`, `code`, `canary` | proxy |
| `llmchaos_proxy_latency_seconds` | histogram | `route` | proxy |
| `llmchaos_canary_probe_total` | counter | `probe_set`, `kind`, `target`, `outcome` (pass, fail, error) | canary |
| `llmchaos_canary_pass_ratio` | gauge | `probe_set`, `target` | canary |
| `llmchaos_canary_logprob_drift` | gauge | `probe_set`, `target` | canary |
| `llmchaos_canary_prefix_divergence` | gauge | `prefix`, `target` | canary |
| `llmchaos_canary_alert` | gauge (0/1) | `detector`, `target` | canary |
| `llmchaos_canary_latency_seconds` | histogram | `kind` | canary |
| `llmchaos_experiment_phase` | gauge (1 = current) | `experiment`, `phase` | controller |
| `llmchaos_engine_hook_seconds` | histogram | `rank` | engine plugin |

## Run directory

```text
runs/audit.jsonl       # append-only audit of every inject, recover and panic (all runs)
runs/<UTC timestamp>_<experiment>/
  spec.resolved.yaml   # defaults + seed filled in
  targets.json         # resolved injector endpoints (used by panic)
  events.jsonl         # phases, inject/recover, alerts (typed events)
  canary.jsonl         # every ProbeResult
  load.jsonl           # every load request (latency, tokens, status, output hash)
  metrics/*.csv        # Prometheus range-query snapshots
  summary.json         # verdict, TTD, impact
  report.html          # self-contained
```

## Security and safety design

- **Defence in depth:** lab mode env + target allow-list + (k8s) namespace label + FCP token + localhost bind.
- **Dead-man switch:** leases make every fault temporary by construction.
- **Least privilege:** only the node agent is privileged; the engine plugin runs with vLLM's privileges; the control plane needs none.
- **Audit:** every inject, recover and panic goes to append-only JSONL (`runs/audit.jsonl`). The record format is in the [safety README](../src/llm_chaos/safety/README.md#audit-record-schema-version-1).

## Extension points

| Entry-point group | Registers | Example |
|---|---|---|
| `llm_chaos.faults` | fault type → (params model, executor, metadata) | third-party `model.attention_mask_corrupt` |
| `llm_chaos.probes` | probe kind → probe class | domain-specific golden checks |
| `vllm.general_plugins` | pin check only (`llm_chaos.integrations.vllm.plugin:register`); the plugin itself is passed as `--worker-extension-cls` (ADR-0006) | n/a |
