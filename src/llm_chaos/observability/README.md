# `llm_chaos.observability`: metrics, logs, events

> Status: `metrics.py` holds the injector fault metrics (`FaultMetrics`, LC-012), the proxy metrics (`ProxyMetrics`, LC-016) and the canary metrics (`CanaryMetrics`, LC-019). `events.py` holds the typed run events and their JSONL sink, and `prometheus.py` an instant-query client (LC-014). `health.py` holds `check_health`, the `GET /health` check of baseline B1 (LC-024). Logging setup, more event sinks (LC-037) and range queries (LC-045) are not implemented · Cards: LC-012, LC-014, LC-016, LC-021, LC-037 · Owner: R4

## Responsibilities

- **Metrics registry**: one place where every `llmchaos_*` metric is declared, with its labels and help text. The list must match [docs/03-architecture.md, section "Metrics"](../../../docs/03-architecture.md#metrics).
- **Logging setup**: JSON logs for services and Rich logs for the CLI. Set once in `cli` or at service start.
- **Event bus**: typed events (`PhaseChanged`, `FaultInjected`, `FaultRecovered`, `AlertFired`, `ProbeFailed`) written to `events.jsonl` and fanned out to sinks.
- **Grafana annotations**: an optional sink that posts injection and recovery events to the Grafana HTTP API, so that dashboards show *when* faults happened.
- **Prometheus queries**: a small helper for range and instant queries used by the steady-state and abort evaluation and by report snapshots.

## Dashboards

The dashboard JSON lives in `deploy/grafana/dashboards/`. The main dashboard has two rows that must stay visually separate:

1. **Classic health**: request rate, error rate, p50/p99 latency, GPU utilisation, KV usage.
2. **Canary truth**: pass ratio, logprob drift, active alerts, active faults.
