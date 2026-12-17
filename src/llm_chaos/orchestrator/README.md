# `llm_chaos.orchestrator`: experiment runner

> Status: v1 implemented (LC-014): one experiment, proxy and node faults, embedded or external canary, PromQL conditions; classic baselines B1/B2 and the verdict (LC-024) · Cards: LC-014 (v1), LC-024 (verdict), LC-044 (v2) · Owner: R1

## Purpose

This package executes one `Experiment` end to end and leaves a complete, reproducible run directory behind.

```python
from llm_chaos.orchestrator import Orchestrator, OrchestratorConfig
from llm_chaos.spec import load_experiment

result = await Orchestrator(OrchestratorConfig.from_env()).run(load_experiment(path))
result.path, result.summary.outcome
```

## Phases

```text
PRECHECK → STEADY_STATE → INJECT → OBSERVE → RECOVER → VERIFY → REPORT → DONE
              │ fail                 │ abort condition, failed inject, error, Ctrl-C
              └──> ABORTED <─────────┘   (RECOVER always runs; VERIFY only after a completed run)
```

1. **PRECHECK**: refuse what v1 cannot run (see below), check the lab guard on every host the spec names, write `targets.json`, then `GET /v1/healthz` and `/v1/capabilities` on every injector a fault uses. A refusal raises (`UnsupportedSpecError`, `GuardRefusedError`, `PrecheckError`) with nothing injected; the run directory still holds the spec, the events and a summary with outcome `precheck_failed`.
2. **STEADY_STATE**: start the canary (and the load, once LC-017 exists), then evaluate the hypotheses every `evalInterval` for `steadyState.duration`. If one does not hold, the run is ABORTED before anything is injected.
3. **INJECT / OBSERVE**: each fault is injected at `start` (counted from the end of the steady state), its lease is renewed every `ttl / 3`, and it is deleted at `start + duration`. An instantaneous fault (no `duration`) is deleted at RECOVER. Abort conditions and canary alerts are read every `evalInterval`.
4. **RECOVER**: `DELETE` every fault whose inject was sent and not yet confirmed recovered, even when the inject answer never came. It is shielded from cancellation. A failed DELETE is recorded (summary, event, audit); the injector's lease still recovers the fault when it expires.
5. **VERIFY**: evaluate the hypotheses every `evalInterval` until they all hold or `recovery.verify` runs out.
6. **REPORT**: write `summary.json`. `report.html` and the metric snapshots come with LC-045.

`dryRun` runs PRECHECK (read-only FCP calls) and writes the planned timeline as `FaultInjected` events with `planned: true`. It starts no canary, injects nothing and does not wait.

## Conditions (hypotheses and abort)

- A condition reads a canary signal (embedded runner or `GET /v1/canary/status`) or one PromQL value (the query must return one series; aggregate it).
- An evaluation **without data** is skipped: no canary verdict in the window, an empty or NaN PromQL result, or an unreachable Prometheus or canary service.
- A **hypothesis** holds over the steady-state window when every evaluation that had data was true and at least one had data. With `for`, it holds when it was true without a break for the last `for`.
- An **abort condition** fires when the last evaluation had data and was true. With `for`, it fires when it has been true for `for`.
- In VERIFY, a hypothesis holds by the abort rule.

## What v1 refuses

| Spec feature | Card |
|---|---|
| injector `engine` (model and comm faults) | LC-030 |
| injector `k8s` | LC-041 |
| `repeat` (refused by the spec loader) | LC-044 |
| recovery action `reset_prefix_cache` | LC-033 |
| recovery action `restart_engine` | no card yet |
| `load` | accepted, but skipped with a `LoadSkipped` event until LC-017 plugs a `LoadDriver` in |

## Run directory

```text
runs/<UTC timestamp>_<experiment-name>/      (a second run in the same second gets -2, -3, …)
  spec.resolved.yaml   the experiment with defaults and the seed filled in
  targets.json         {experiment, runId, injectors: [InjectorEndpoint]}; written before any inject, for panic
  events.jsonl         typed events (observability/events.py): PhaseChanged, FaultInjected, FaultRecovered,
                       AlertFired, AlertCleared, ConditionResult, LoadSkipped, RunAborted
  canary.jsonl         every ProbeResult of the embedded canary
  summary.json         RunSummary (summary.py): outcome, phases, faults, canary alerts with TTD, conditions, verify
  load.jsonl (LC-017)  metrics/<query>.csv, report.html (LC-045)
```

Every file is camelCase JSON. The fault ids are `<experiment>/<fault>/<run id>`, and each fault's seed is derived from the spec seed and the fault name (`timeline.fault_seed`). The orchestrator also appends its `inject` and `recover` records to `runs/audit.jsonl` (component `orchestrator`).

## Classic baselines and the verdict (LC-024)

From STEADY_STATE to the end of VERIFY, every `evalInterval` also evaluates the classic baselines of [docs/07](../../../docs/07-evaluation-plan.md#baselines-what-classic-monitoring-means) (`baselines.py`):

| Alert | Fires when | Needs |
|---|---|---|
| `B1-health` | `GET <engine.baseUrl>/health` failed 3 times in a row | nothing |
| `B2-error-rate` | the proxy's 5xx share over 1 m is above 5 % | `targets.proxy`, `targets.prometheus` |
| `B2-p99-latency` | the proxy's p99 over 1 m is above 2× the steady-state p99 (`steadyStateP99S`) | the same, and traffic during the steady state |

Their alerts go into `classicAlerts` and the canary detectors' into `canaryAlerts`, each with its TTD. The events are `AlertFired`/`AlertCleared` with `source: classic | canary`. B3 and B4 are not implemented.

`verdict.decide` sets `summary.verdict`, counting only alerts that fired after the first injection:

| Verdict | When | `verdictNote` |
|---|---|---|
| `ABORTED` | the run aborted | — |
| `LOUD_DETECTED` | a classic alert fired | — |
| `SILENT_DETECTED` | only a canary alert fired | severity ≥ S1 is assumed until LC-050 measures it |
| `null` | no alert fired, a dry run, a refused PRECHECK | why: `NO_EFFECT` vs `SILENT_MISSED` needs LC-050 |

## Layout

| Module | Role |
|---|---|
| `runner.py` | `Orchestrator`, `RunResult`: the phases |
| `connectors.py` | `Connectors`: the FCP, canary, Prometheus, canary-status and health-check factories (the orchestrator imports no HTTP library); `LoadDriver` |
| `conditions.py` | `ConditionTracker` (the semantics above), `ConditionReader`, embedded and external canary sources |
| `faults.py` | `FaultDriver`: inject, heartbeat, recover, audit |
| `baselines.py` | `ClassicMonitor` (B1, B2) and `AlertBook` (alert transitions for both kinds) |
| `verdict.py` | `decide(summary)`: the verdict and its note |
| `timeline.py` | `plan_faults`: ids, seeds, offsets |
| `targets.py` | v1 refusals, the lab guard on every host, `targets.json` |
| `rundir.py`, `summary.py`, `config.py`, `errors.py` | the run directory, `summary.json`, settings, errors |

## Dependencies

- May import: spec, control (client), safety, canary (client and embedded runner), loadgen, observability, k8s, report.
- Must not import: torch, vllm, proxy, node_agent, integrations, faults, or any heavy library (httpx included): HTTP goes through `Connectors`.

## Tests

- `tests/unit/orchestrator/`: the condition semantics, the timeline, the refusals and the guard, the run directory, the B1/B2 rules, the alert book and the verdict.
- `tests/integration/orchestrator/`: the whole flow against the fake engine and the real proxy with its FCP admin app, in-process. It covers the happy path, an abort by a canary condition and by PromQL, a failed steady state, a controller crash (recovered by the lease), a cancellation, the dry run and the PRECHECK refusals. The verdicts: `api.latency` with a high p99 and a dead engine health check give `LOUD_DETECTED`, and a `corrupt` engine gives `SILENT_DETECTED`.
