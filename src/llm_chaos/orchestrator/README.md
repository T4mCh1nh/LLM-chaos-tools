# `llm_chaos.orchestrator`: experiment runner

> Status: not implemented · Cards: LC-014 (v1), LC-044 (v2) · Owner: R1

## Purpose

This package executes one `Experiment` end to end and leaves a complete, reproducible run directory behind.

## Phases

```text
PRECHECK → STEADY_STATE → INJECT → OBSERVE → RECOVER → VERIFY → REPORT
              │ fail                 │ abort condition
              └──> ABORTED <─────────┘   (always runs RECOVER)
```

1. **PRECHECK**: resolve targets, check the lab guard, ping every injector `/v1/healthz` and confirm `/v1/capabilities` covers the requested fault types.
2. **STEADY_STATE**: start the load and the canary, then evaluate the hypotheses (PromQL or canary metrics) over `steadyState.duration`. If they fail, abort before injecting.
3. **INJECT / OBSERVE**: follow the timeline of fault steps (`start`, `duration`), heartbeat the leases, evaluate abort conditions every `evalInterval`, and stream events.
4. **RECOVER**: `DELETE` every fault, run `recovery.actions` (e.g. `reset_prefix_cache`), and confirm `recovered`.
5. **VERIFY**: check that the system returns to the steady state within `recovery.verify`.
6. **REPORT**: hand the run directory to `llm_chaos.report`.

## Run directory

```text
runs/<UTC timestamp>_<experiment-name>/
  spec.resolved.yaml   targets.json   events.jsonl   canary.jsonl
  metrics/<query>.csv  summary.json   report.html
```

## Dependencies

- May import: spec, control (client), safety, canary (client and embedded runner), loadgen, observability, k8s, report.
- Must not import: torch, vllm, proxy, node_agent, integrations.

## Tests

`tests/integration/orchestrator/`: the whole flow against a fake engine and in-process FCP servers with dummy faults. Cover the abort path and the guarantee that RECOVER always runs.
