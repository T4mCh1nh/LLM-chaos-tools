# `llm_chaos.report`: run reports

> Status: not implemented · Cards: LC-045 · Owner: R5

## Purpose

This package turns a run directory into `summary.json` (machine-readable) and `report.html` (a single self-contained file that a reviewer can open offline).

## `summary.json` (draft)

LC-014 writes the first version (`RunSummary` in `orchestrator/summary.py`, camelCase keys), and LC-024 adds `classicAlerts`, `steadyStateP99S`, `verdict` and `verdictNote`. This card adds `impact`. The example below is still the target shape, in snake_case.

```json
{
  "experiment": "kv-bitflip-silent",
  "seed": 1234,
  "faults": [{"name": "flip-kv", "type": "model.kv_bitflip", "injected_at": "...", "recovered_at": "..."}],
  "classic_alerts": [],
  "canary_alerts": [{"detector": "cusum/logprob_drift", "fired_at": "...", "ttd_s": 23.4}],
  "verdict": "SILENT_DETECTED",
  "impact": {"divergence_rate": 0.31, "error_rate_delta": 0.0, "p99_latency_delta_s": 0.02}
}
```

Verdicts: `NO_EFFECT`, `LOUD_DETECTED` (classic alerts fired), `SILENT_DETECTED` (only the canary fired), `SILENT_MISSED` (impact measured, nothing fired), `ABORTED`.

## `report.html`

It contains a timeline (phases, faults, alerts), the classic-health and canary-truth charts on a shared time axis, a detection table and the resolved spec. Embed all data and CSS so that the file works offline.
