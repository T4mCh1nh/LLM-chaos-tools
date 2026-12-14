# `llm_chaos.canary`: silent-failure detection

> Status: not implemented · Cards: LC-018, LC-019, LC-020, LC-034, LC-035, LC-046 · Owner: R3 · Contract: [docs/05-canary-detection.md](../../../docs/05-canary-detection.md)

## Purpose

The canary decides whether the **content** produced by the serving stack is still correct, continuously and cheaply, and exports that judgment as metrics and alerts.

## Planned layout

```text
canary/
  probes/        golden_exact.py  logprob_fingerprint.py  prefix_differential.py  cross_replica.py  echo_checksum.py
  golden/        JSONL loader/validator + builder (high-margin selection, calibration)
  comparators/   exact / regex / numeric / json / logprob-distance
  detectors/     threshold.py  ewma.py  cusum.py
  scheduler.py   rate, jitter, token budget, per-probe intervals
  service.py     long-running mode: `llmchaos canary serve` (FastAPI /metrics + /v1/canary/status)
  embedded.py    in-experiment mode used by the orchestrator
```

## Contracts

- A probe returns a `ProbeResult(probe_id, kind, target, ok, score, details, latency_s, ts)`. `ok` is a **content verdict** and never depends on HTTP status alone. An HTTP error is `outcome=error`, which is distinct from `fail`.
- Golden-set records follow the JSONL format in docs/05. Baselines carry the model, the vLLM version and the dtype, and a probe set refuses to run against a mismatched target.
- Metrics: `llmchaos_canary_probe_total`, `llmchaos_canary_pass_ratio`, `llmchaos_canary_logprob_drift`, `llmchaos_canary_alert`, `llmchaos_canary_latency_seconds`.
- Canary requests carry the header `X-LLMChaos-Canary: 1` so that the proxy can tell them apart.

## Dependencies

- May import: httpx, numpy, pydantic, observability, spec.
- Must not import: torch, vllm, any injector.

## Tests

Unit tests for the comparators and detectors (synthetic series with a known change point). Integration tests run the probes against a fake engine that can be told to "corrupt" its answers.
