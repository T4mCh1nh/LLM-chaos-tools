# 07 · Evaluation plan

The evaluation turns the tool into a research contribution: measured evidence about how LLM serving fails and how well content-level canaries catch it.

## Research questions

| ID | Question | Main output |
|---|---|---|
| **RQ1** | *Manifestation*: which faults are loud and which are silent? How does user-visible harm depend on fault type and severity? | fault × severity → symptom matrix |
| **RQ2** | *Detection*: how well do canary probes (C-01..C-05, alone and combined) detect silent faults, compared with classic monitoring? | recall, time-to-detect, false-alert rate |
| **RQ3** | *Cost*: what throughput and latency overhead does probing add, and what is the detection-vs-cost trade-off? | overhead curve, Pareto front |
| RQ4 (Could) | *Sensitivity*: which bit positions, layers and tensors (K, V, weights) cause the most harm? | sensitivity heatmap |

## Setup

| Item | Value (fill in at LC-051) |
|---|---|
| GPU / driver / CUDA | e.g. 1× RTX 4090 24 GB / 5xx / 12.x |
| vLLM version | pinned (ADR-0002) |
| Models | Qwen2.5-1.5B-Instruct (main), Qwen2.5-7B-Instruct (TP=2 and generalisation check) |
| dtype / KV dtype | bf16 / auto |
| Load | Poisson, rps ∈ {2, 6, 12}, `chat-mix-small` dataset, shared system prompt for prefix experiments |
| Canary default | golden every 5 s, fingerprint every 10 s, prefix-diff every 5 s |

Everything goes in `benchmarks/results/summary/<campaign>/env.json`.

## Measuring harm (ground truth)

A fault is *harmful* only if users would receive worse answers. Two complementary measures:

1. **Output divergence** (all load requests): with `captureReference: true`, compare each output during the fault with the fault-free reference for the same prompt. Normalise whitespace, then compute an exact-match flag and a token-level edit distance. **Subtract the fault-free divergence** measured in the same setup, because nondeterminism is not zero (spike LC-006).
2. **Task accuracy** (held-out set): 200 verifiable questions (arithmetic word problems, e.g. a sample of GSM8K, which is MIT-licensed, plus team-written factual and JSON tasks) that are **disjoint from the canary sets**. They are asked during the fault window, and harm is the accuracy drop in percentage points against the fault-free run.

**Severity classes:** S0 *no effect* (within noise) · S1 *degraded* (divergence up, accuracy drop < 5 pp) · S2 *harmful* (accuracy drop ≥ 5 pp) · S3 *catastrophic* (garbage, NaN, crashes).

## Verdict per run

| Verdict | Condition |
|---|---|
| `NO_EFFECT` | severity S0 |
| `LOUD_DETECTED` | a classic baseline alert fired during the fault |
| `SILENT_DETECTED` | no classic alert, a canary detector fired, severity ≥ S1 |
| `SILENT_MISSED` | no alert at all, severity ≥ S1 |
| `FALSE_ALERT` | a canary alert with severity S0 (counted against FPR) |

An alert counts when it **fires** after the first injection and before the end of VERIFY. The window runs past the fault's end because B2 reads 1 m rates and lags behind. An alert that was already firing before the first injection does not count. An aborted run gets `ABORTED`.

Until the harm measurement exists (LC-050), the orchestrator (`orchestrator/verdict.py`) gives `LOUD_DETECTED`, gives `SILENT_DETECTED` with a note that severity ≥ S1 is assumed, and leaves the verdict `null` with a note when no alert fired, because `NO_EFFECT` and `SILENT_MISSED` cannot be told apart yet.

## Baselines (what "classic monitoring" means)

| ID | Baseline | Rule |
|---|---|---|
| B1 | Health check | `GET /health` fails 3× in a row |
| B2 | Gateway SLO | 5xx rate > 5 % over 1 m, or p99 e2e latency > 2× steady-state p99 |
| B3 | Engine metrics | queue length or KV usage outside the steady-state mean ± 4σ |
| B4 | GPU telemetry | DCGM XID errors, ECC counters, throttle reasons |

**How B1 and B2 run (LC-024).** The orchestrator evaluates them at every `evalInterval` from STEADY_STATE to the end of VERIFY (`orchestrator/baselines.py`), and each rule is its own alert with its own TTD:

- `B1-health` fires on the third failed `GET <engine.baseUrl>/health` in a row (a timeout, a refused connection or a non-2xx answer), and the next success clears it.
- `B2-error-rate` is `sum(rate(llmchaos_proxy_requests_total{code=~"5.."}[1m])) / sum(rate(llmchaos_proxy_requests_total[1m])) > 0.05`.
- `B2-p99-latency` compares `histogram_quantile(0.99, sum by (le) (rate(llmchaos_proxy_latency_seconds_bucket[1m])))` with 2× the same quantile read over the whole steady state at its end.
- B2 counts all proxy traffic, canary included, and needs `targets.proxy` and `targets.prometheus`. An evaluation without data (no traffic, Prometheus unreachable) leaves an alert as it was. Without a steady-state p99, the latency rule is off for the run.

B3 and B4 are not implemented yet.

Simulated bit flips do not raise ECC or XID events, so B4 cannot detect them by construction. This is realistic for SDC, which by definition escapes hardware checks, and it is stated as a threat to validity.

## Campaign matrix (v1)

| Fault | Varied factors | Levels | Seeds | Runs |
|---|---|---|---|---|
| F-MDL-01 weight bit-flip | bit × elements × layer depth | 3 × 3 × 3 | 5 | 135 |
| F-MDL-02 KV bit-flip | bit × blocks/event × targetRequests | 3 × 2 × 2 | 5 | 60 |
| F-MDL-03 prefix-cache corruption | bit × blocks corrupted | 2 × 2 | 5 | 20 |
| F-API-04 request mutation | mutation kind | 3 | 5 | 15 |
| Loud controls: F-API-01, F-INF-01, F-GPU-01, F-COM-01 | severity | 2 each | 5 | 40 |
| Fault-free soak (FPR) | load level | 3 × 2 h | n/a | 3 |

About 270 runs at roughly 6 min each comes to about 27 GPU-hours, plus 6 h of soak. Plan for **2×** that to cover re-runs.

## Metrics and statistics

- **Detection recall** per probe kind and combination: detected / (silent runs with severity ≥ S1), with a **Wilson 95 % interval**.
- **Time-to-detect (TTD):** first alert minus injection time. Report the median, p90 and a CDF.
- **False-alert rate:** alerts per hour in the fault-free soak, plus `FALSE_ALERT` verdicts. With zero events, report the rule-of-three upper bound.
- **Overhead:** throughput (output tokens/s) and p50/p99 TTFT and TPOT with the canary off versus probe rates {0.1, 0.5, 1, 2} probes/s. Mean ± 95 % bootstrap CI over 5 repetitions.
- **RQ3 trade-off:** recall and TTD versus overhead, with the Pareto-optimal configurations highlighted.

## Figures and tables to produce

1. Fault × severity symptom matrix (heatmap: harm, classic alert yes/no).
2. Detection recall per probe kind, per fault (grouped bars with CIs).
3. TTD CDF per probe kind.
4. Overhead vs probe rate (two panels: throughput, p99 TTFT).
5. Recall vs overhead Pareto plot.
6. (RQ4) Harm heatmap: bit position × layer depth, separately for K, V and weights.

Each figure is generated by one script in `benchmarks/analysis/` from `results/summary/`.

## Threats to validity

- **Construct:** simulated bit flips approximate real SDC and memory errors, but real faults may be correlated, intermittent or in compute units rather than memory.
- **Internal:** inference nondeterminism can be mistaken for faults. We mitigate it with reference subtraction, high-margin probes and fault-free soaks.
- **External:** one engine (vLLM, one version), small models (1.5B–7B) and consumer or datacentre GPUs of one generation. Results may not transfer to larger models, other engines or quantized weights.
- **Bias:** the canary sets and the harm sets are built by the same team. We keep them disjoint and publish both.
