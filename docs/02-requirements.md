**English** | [Tiếng Việt](vi/02-requirements.md)

# 02 · Requirements

Priorities use MoSCoW: **M**ust, **S**hould, **C**ould, **W**on't (this version). The milestone columns refer to [08-roadmap.md](08-roadmap.md).

## Actors

| Actor | Description |
|---|---|
| **SRE / ML platform engineer** (primary) | Runs experiments against a lab or staging serving stack and operates the canary service |
| **Researcher** | Runs evaluation campaigns and analyses detection quality |
| **CI pipeline** | Runs experiments automatically, e.g. before upgrading vLLM or the model |
| **Lab admin** | Owns the GPU hosts and grants node-agent privileges |

## Use cases

| ID | Use case | Actor | Main flow (short) |
|---|---|---|---|
| UC-01 | Run an experiment | SRE | write or choose YAML → `llmchaos validate` → `llmchaos run` → read the report |
| UC-02 | Inject an ad-hoc fault | SRE | `llmchaos inject <type> --ttl 60s ...` → observe in Grafana → `llmchaos recover` |
| UC-03 | Emergency stop | SRE | `llmchaos panic` → every injector recovers every fault |
| UC-04 | Operate a continuous canary | SRE | `llmchaos canary serve` → Prometheus scrape → alert rules |
| UC-05 | Build and calibrate a golden set | SRE / Researcher | `llmchaos canary build-golden` against a fault-free engine under varied load |
| UC-06 | Watch the system | SRE | Grafana: "Classic health" vs "Canary truth" + fault annotations |
| UC-07 | Run an evaluation campaign | Researcher | campaign YAML → N runs × seeds → aggregated summaries and figures |
| UC-08 | Add a custom fault or probe | Developer | implement the Fault/Probe interface → register through an entry point → test |
| UC-09 | Gate an engine upgrade in CI | CI | run the smoke + silent-fault suite against a candidate image → fail on missed detection |

## Functional requirements

### Experiment spec & orchestration

| ID | Requirement | Priority | Milestone |
|---|---|---|---|
| FR-01 | Load and validate experiment YAML (`llmchaos.dev/v1alpha1`) with field-level errors and export a JSON Schema | M | M1 |
| FR-02 | Execute the phases PRECHECK → STEADY_STATE → INJECT/OBSERVE → RECOVER → VERIFY → REPORT | M | M1 |
| FR-03 | Evaluate abort conditions (PromQL or canary signal, with `for:` duration). On abort, RECOVER still runs | M | M1 |
| FR-04 | `--dry-run`: resolve and validate everything and contact injectors read-only, without injecting | S | M1 |
| FR-05 | Multiple faults per experiment on a timeline. Campaigns with repetitions and seed sweeps | S | M3 |
| FR-06 | Ad-hoc CLI `inject`, `recover`, `panic`, `faults list` | M | M1 |
| FR-07 | Write a complete run directory (resolved spec, events, canary results, metric snapshots, summary) | M | M1 |

### Faults

| ID | Requirement | Priority | Milestone |
|---|---|---|---|
| FR-10 | API faults: latency and error (M); stream cut (S); silent request mutation (S) | M/S | M1/M2 |
| FR-11 | Infra faults: process kill (M); process pause (S); network delay/loss (S); pod kill (S) | M/S | M1/M3 |
| FR-12 | GPU faults: compute hog (M); memory pressure (S); clock/power throttle (S) | M/S | M1/M3 |
| FR-13 | Model-state faults inside vLLM: weight bit-flip, KV-cache bit-flip, prefix-cache corruption (M); activation noise (C) | M/C | M2 |
| FR-14 | Communication faults with TP=2: straggler rank, all-reduce delay (S); all-reduce corruption (C) | S/C | M3 |
| FR-15 | Dtype-aware bit selection: sign, exponent MSB, exponent, mantissa, random, explicit index | M | M2 |
| FR-16 | Selectors for model faults: layers, K/V, block count or ids, element count, ranks, target requests (any, canary, non-canary) | M | M2 |
| FR-17 | Fault registry with discovery through Python entry points (third-party faults) | S | M1 |

### Safety

| ID | Requirement | Priority | Milestone |
|---|---|---|---|
| FR-20 | Lab guard: injectors refuse unless lab mode is on and the target is allow-listed (k8s: the namespace label too) | M | M1 |
| FR-21 | TTL lease per fault with heartbeat. Injectors auto-recover when the lease expires (dead-man switch) | M | M1 |
| FR-22 | Idempotent recovery. Reversible faults restore the original state bit-exactly from an undo log | M | M1/M2 |
| FR-23 | Panic: recover every fault on every known injector | M | M1 |
| FR-24 | Append-only audit log of every inject and recover (who, what, params, seed, result) | M | M1 |
| FR-25 | Host-state changes (clocks, power, tc) are persisted before they are applied, so recovery survives crashes | S | M3 |

### Canary & detection

| ID | Requirement | Priority | Milestone |
|---|---|---|---|
| FR-30 | C-01 `golden_exact` probes with exact, regex, numeric and JSON matching | M | M1 |
| FR-31 | C-02 `logprob_fingerprint` probes using prompt logprobs, compared to a calibrated baseline | M | M1 |
| FR-32 | C-03 `prefix_differential` probes: cache hit vs `cache_salt`-forced miss on hot prefixes | M | M2 |
| FR-33 | C-05 `echo_checksum` probes that need no baseline | S | M1 |
| FR-34 | C-04 `cross_replica` probes that compare replicas and localise the faulty one | S | M3 |
| FR-35 | Golden-set builder: candidate generation, high-margin selection, calibration under load, sidecar meta file | M | M1 |
| FR-36 | Detectors: threshold (M), EWMA (M), CUSUM (S), with `for:` debounce | M/S | M2 |
| FR-37 | Long-running canary service with `/metrics` and `/v1/canary/status` | M | M1 |
| FR-38 | Scheduler with per-set interval, jitter and token budget | S | M2 |
| FR-39 | Refuse to run a probe set whose meta (model, engine version, dtype) does not match the target | S | M2 |

### Observability, load, reporting

| ID | Requirement | Priority | Milestone |
|---|---|---|---|
| FR-40 | Prometheus metrics as listed in [03-architecture.md](03-architecture.md#metrics) | M | M1 |
| FR-41 | Grafana dashboard with separate "Classic health" and "Canary truth" rows | M | M1 |
| FR-42 | Grafana annotations for inject, recover and alert events | S | M2 |
| FR-43 | HTML + JSON report with timeline, detection table and verdict (`SILENT_DETECTED`, …) | M | M3 |
| FR-50 | Load generator: constant, Poisson and burst patterns; built-in dataset; streaming; seeded | M | M1 |
| FR-51 | Reference capture of fault-free outputs, to measure divergence during faults | S | M2 |

### Platform & evaluation

| ID | Requirement | Priority | Milestone |
|---|---|---|---|
| FR-60 | Docker Compose lab stack (vLLM + Prometheus + Grafana + DCGM exporter) | M | M0 |
| FR-61 | Engine image with the plugin installed; injector images | M | M2 |
| FR-62 | k3s deployment (kustomize) with node agent as a DaemonSet | S | M3 |
| FR-63 | k8s actions: pod kill, network chaos in a pod namespace | S | M3 |
| FR-70 | Campaign runner + harm measurement (task-accuracy drop / output divergence) | M | M4 |
| FR-71 | Sensitivity study tooling (bit position × layer × tensor) | C | M4 |
| FR-80 | Custom web UI | W | n/a |
| FR-81 | Engines other than vLLM | W | n/a |

## Non-functional requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-01 | Safety | After the controller is lost, every fault is recovered within TTL + 10 s. After `panic`, no fault remains active (tested). |
| NFR-02 | Reproducibility | Same spec + seed + engine state produce the same fault targets (blocks, elements, bits). The seed is always recorded. |
| NFR-03 | Overhead | With no active fault: proxy ≤ 2 ms p50 / ≤ 5 ms p99 added latency; engine plugin ≤ 1 % throughput loss. Canary at its default rate costs ≤ 5 % throughput. |
| NFR-04 | Detection quality | Targets in the charter (O2) are evaluated and reported honestly, including misses. |
| NFR-05 | Portability | The control plane is pure Python and runs on Linux, macOS and Windows. Injectors run on Linux + NVIDIA. Validated on one 24 GB GPU. |
| NFR-06 | Usability | Quickstart ≤ 15 min (model download excluded). Every CLI error states the cause and a fix. |
| NFR-07 | Maintainability | ruff clean, mypy strict (except `integrations/`), unit coverage ≥ 70 % for pure packages, module READMEs current. |
| NFR-08 | Compatibility | Exactly one pinned vLLM version per release, with a documented upgrade procedure (re-run spike checks + GPU tests). |
| NFR-09 | Security | FCP requires a bearer token and binds to 127.0.0.1 unless configured otherwise. No secrets in logs or reports. |
| NFR-10 | Documentation | MD is the source of truth, HTML is generated, and CI fails when they drift. Every contract change updates its doc. |

## Constraints

- 14-week schedule, one developer, limited GPU budget.
- vLLM internals change between versions, so the integration is isolated in `integrations/vllm` and pinned.
- GPU clock and power control needs root on bare metal, which rented container GPUs often do not allow.
- Models: prefer permissively licensed models (e.g. Qwen2.5 Instruct, Apache-2.0) so that demos and published data carry no licence risk.

## Traceability (summary)

| Requirement group | Packages | Cards |
|---|---|---|
| FR-01..07 | `spec`, `orchestrator`, `cli` | LC-010, LC-014, LC-015, LC-044 |
| FR-10..17 | `faults/*`, `proxy`, `node_agent`, `integrations/vllm`, `k8s` | LC-011, LC-016, LC-022, LC-030..036, LC-041..043 |
| FR-20..25 | `safety`, `control` | LC-012, LC-013 |
| FR-30..39 | `canary` | LC-018..020, LC-034, LC-035, LC-046 |
| FR-40..51 | `observability`, `loadgen`, `report` | LC-017, LC-021, LC-045 |
| FR-60..71 | `deploy`, `benchmarks` | LC-004, LC-040, LC-050..052 |
