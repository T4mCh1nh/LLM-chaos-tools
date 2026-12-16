# `llm_chaos.canary`: silent-failure detection

> Status: runner, `golden_exact` + `echo_checksum` probes, comparators, `threshold` detector, scheduler, service and status client done (LC-019); the rest is not implemented · Cards: LC-018, LC-019, LC-020, LC-034, LC-035, LC-046 · Owner: R3 · Contract: [docs/05-canary-detection.md](../../../docs/05-canary-detection.md)

## Purpose

The canary decides whether the **content** produced by the serving stack is still correct, continuously and cheaply, and exports that judgment as metrics and alerts.

## Layout

```text
canary/
  results.py     ProbeResult, Outcome (pass/fail/error), CanaryStatus            LC-019
  errors.py      CanaryError, ProbeSetError, CanaryConfigError, ProbeRequestError LC-019
  golden/        records.py (one model per runnable kind), loader.py (JSONL + meta sidecar)   LC-019; builder: LC-018
  comparators/   text.py: exact / exact_stripped / regex / numeric / json        LC-019; logprob distance: LC-020
  probes/        base.py (request + result), golden_exact.py, echo_checksum.py   LC-019
                 logprob_fingerprint (LC-020), prefix_differential (LC-034), cross_replica (LC-046)
  signals.py     PassRatioWindow, SIGNAL_SOURCES                                 LC-019
  detectors/     threshold.py                                                    LC-019; ewma, cusum: LC-035
  scheduler.py   jitter, record cycle, token budget                              LC-019
  runner.py      CanaryRunner: embedded mode (the orchestrator) and the core of the service   LC-019
  service.py     create_canary_app: /health, /v1/canary/status, /metrics (port 9500)          LC-019
  client.py      fetch_status: read a running service (`mode: external`)         LC-019
```

## How the runner works

- One task per probe set. It waits a random first offset, then each tick runs **one** record (the next of a seeded shuffled cycle) and sleeps `interval` ± 20 %.
- All randomness (offsets, jitter, record order, echo nonces) comes from `SeedSequence(seed)`, so the same seed gives the same schedule and the same nonces.
- After each result: the `pass_ratio` windows (per set and per target) move on, the metrics are updated, each detector is fed the target-level signal, and `on_result` is called (the orchestrator writes `canary.jsonl` from it).
- The runner refuses at construction what it cannot run, rather than sit silent: `mode: external`, `ewma`/`cusum` detectors (LC-035), a detector whose signal no configured probe set produces, a probe set listed twice, a set whose meta file names another model (FR-39), and probe kinds of later cards.
- The caller picks the base URL according to `canary.via` (proxy or engine). `hotPrefixes` is read by `prefix_differential` (LC-034).
- `llmchaos canary serve` (the CLI wiring of `service.py`) is not part of LC-015's command list; it needs its own card.

## Contracts

- A probe returns a `ProbeResult(probe_set, probe_id, kind, target, outcome, ok, score, details, latency_s, tokens, ts)` (`results.py`; camelCase in `canary.jsonl`). `ok` is a **content verdict** and never depends on HTTP status alone. An HTTP error is `outcome=error`, which is distinct from `fail` and is left out of `pass_ratio`.
- Golden-set records follow the JSONL format in docs/05. Baselines carry the model, the vLLM version and the dtype, and a probe set refuses to run against a mismatched target. Today only the meta file's `model` is checked; the engine version and dtype checks come with the full meta schema (LC-018).
- Metrics (declared in `observability/metrics.py`, `CanaryMetrics`): `llmchaos_canary_probe_total`, `llmchaos_canary_pass_ratio`, `llmchaos_canary_logprob_drift`, `llmchaos_canary_prefix_divergence`, `llmchaos_canary_alert`, `llmchaos_canary_latency_seconds`.
- Service: `GET /v1/canary/status` returns `CanaryStatus` (`target`, `signals`, `alerts`, `probeSets`).
- Canary requests carry the header `X-LLMChaos-Canary: 1` so that the proxy can tell them apart.

## Dependencies

- May import: httpx, numpy, fastapi (the service only), pydantic, observability, spec.
- Must not import: torch, vllm, any injector.

## Tests

Unit tests for the comparators and detectors (synthetic series with a known change point). Integration tests run the probes against a fake engine that can be told to "corrupt" its answers.
