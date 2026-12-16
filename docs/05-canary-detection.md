**English** | [Tiếng Việt](vi/05-canary-detection.md)

# 05 · Canary & silent-failure detection

## Goal

Classic monitoring answers "is it up and fast?". The canary answers **"is it still right?"**. It does so continuously, cheaply, and in a way that can be alerted on and attributed to a replica or cache.

## What a silent failure looks like

| Signal | During a silent fault |
|---|---|
| HTTP status | 200 |
| Latency (TTFT, TPOT, e2e) | normal |
| GPU utilisation, memory, temperature | normal |
| vLLM queue, KV usage | normal |
| **Output** | fluent but wrong: wrong arithmetic, wrong facts, language switch, repetition, malformed JSON, subtle logprob drift |

So canary verdicts are based on **content only** (AGENTS.md rule 5).

## Probe kinds

| ID | Kind | How it works | Detects best | Blind spots | Cost per probe |
|---|---|---|---|---|---|
| C-01 | `golden_exact` | Short prompts with verifiable answers (arithmetic, sorting, facts, JSON) at temperature 0. Compare with exact, regex, numeric or JSON matching | strong corruption, config drift (F-API-04) | subtle drift that does not flip the answer | ~20–50 tokens |
| C-02 | `logprob_fingerprint` | Send a fixed passage with `prompt_logprobs` and `max_tokens=1` (prefill only). Compare per-token logprobs with a calibrated baseline (mean and max absolute delta) | weight corruption, any persistent numeric drift | transient per-request faults | ~100–200 prompt tokens, no decode |
| C-03 | `prefix_differential` | For each hot prefix: request A without salt (uses the shared prefix cache) and request B with a random `cache_salt` (forces fresh compute). Compare the outputs or logprobs of A and B | prefix-cache corruption (F-MDL-03) | faults that hit both paths equally (e.g. weights) | 2 × (prefix + ~24 tokens) |
| C-04 | `cross_replica` | Send the same probe to replicas R1..Rn (n ≥ 2, ideally 3) and compare. A majority vote localises the faulty replica | replica-local faults (one bad GPU) | faults that hit all replicas | n × probe |
| C-05 | `echo_checksum` | "Repeat exactly: `<random 24-char nonce>`". Expected output = nonce. Needs no baseline | severe corruption, tokenizer or sampling bugs | subtle drift | ~40 tokens |

## Golden set format

One JSON object per line in `canary-sets/*.jsonl`. Fields by kind:

| Field | Kinds | Meaning |
|---|---|---|
| `id` | all | unique, stable |
| `kind` | all | `golden_exact`, `logprob_fingerprint`, `prefix_differential`, `cross_replica`, `echo_checksum` |
| `messages` or `prompt` | C-01, C-03, C-04 | chat messages or a raw completion prompt |
| `expected` | C-01, C-04 | a string, or an object for `match: json` |
| `match` | C-01, C-04, C-05 | `exact`, `exact_stripped`, `regex`, `numeric`, `json` |
| `text` | C-02 | the passage to score (public domain or team-written) |
| `baseline` | C-02, C-03 | filled in by the builder: token logprobs, tolerance stats |
| `prefixRef` | C-03 | path to the hot-prefix file |
| `compare` | C-03 | `text` or `logprobs` |
| `template`, `nonceLength`, `nonceAlphabet` | C-05 | nonce generation |
| `maxTokens` | all | generation cap |
| `minMargin` | C-01 | filled in by the builder: smallest top-1 vs top-2 logprob gap over all generated tokens |
| `tags` | all | free-form |

The sidecar `<set>.meta.json` holds `{model, engine, engineVersion, dtype, kvCacheDtype, tp, createdAt, calibration: {runs, loadLevels, perProbeStats}}`. A set refuses to run against a mismatched target (FR-39).

## The golden-set builder (high-margin selection)

Inference is not batch-invariant: under different load the same temperature-0 prompt can produce different tokens when two candidates are almost tied. The builder therefore keeps only probes whose answers are **far from any tie**.

```mermaid
flowchart TB
  GEN["Generate candidates<br/>(templates × seeds)"] --> RUN["Run each candidate K times<br/>at 3+ load levels, logprobs=2"]
  RUN --> STABLE{"Same output<br/>every time?"}
  STABLE -- no --> DROP["discard"]
  STABLE -- yes --> MARGIN{"min top1-top2 margin<br/>≥ threshold?"}
  MARGIN -- no --> DROP
  MARGIN -- yes --> KEEP["keep + store minMargin,<br/>baseline stats"]
  KEEP --> META["write set + meta.json"]
```

Calibration for C-02 and C-03: run each probe N ≥ 30 times across load levels (idle, medium, high) and store the mean and the standard deviation of the per-token absolute deltas. The alert threshold defaults to `mean + k·std`, with `k` chosen on validation runs to meet the false-alert target.

Spike **[LC-006](spikes/LC-006-nondeterminism.md)** measures how much nondeterminism there actually is on our hardware before we freeze these defaults. The pinned vLLM offers a batch-invariant mode (`VLLM_BATCH_INVARIANT=1`); the spike measures its cost and whether it removes the variation.

## Signals and detectors

| Signal | Computed from | Range |
|---|---|---|
| `pass_ratio` | C-01, C-04, C-05 outcomes over a sliding window | 0–1 |
| `logprob_drift` | C-02: normalised distance to baseline, `(d − mean) / std` | ≥ 0 (z-like) |
| `prefix_divergence` | C-03: fraction of hot-prefix probes with A ≠ B beyond tolerance | 0–1 |
| `replica_disagreement` | C-04: fraction of probes where a replica disagrees with the majority | 0–1 per replica |

| Detector | Use | Params |
|---|---|---|
| `threshold` | simple bounds | `above` or `below`, `for` |
| `ewma` | smooth noisy ratios | `alpha`, `above` or `below` |
| `cusum` | small persistent shifts (weight drift) | `k` (slack), `h` (decision threshold) |

An alert sets `llmchaos_canary_alert{detector,target}=1`, emits an `AlertFired` event, and (in service mode) is picked up by the Prometheus alert rule `LLMCanaryContentFailure`.

## Scheduling and overhead

- Each probe set has an `interval`. The scheduler adds ±20 % jitter so that it does not synchronise with batch boundaries.
- Each tick runs **one** record of the set: the next one of a seeded shuffled cycle. A set then costs one probe per interval whatever its size, and every record runs once per cycle.
- A token budget (`maxTokensPerMinute`) caps the cost over a sliding minute. A probe that would go over is **skipped** (counted in the status), not failed. The overhead is measured in RQ3 at several rates.
- `pass_ratio` is computed over a sliding window (60 s by default) from `pass` and `fail` verdicts only. An `error` (no usable answer: transport error, non-200 status) is not a verdict on content and is left out.
- Canary requests carry `X-LLMChaos-Canary: 1`. The proxy can count them separately, and faults can include or exclude them.
- vLLM's request `priority` can deprioritise canaries **only** when the engine runs with priority scheduling. This is optional and documented in the spike.

## Known limits (state them in reports)

1. **Transient per-request corruption** (F-MDL-02 on random requests) is detected only when it lands on a canary request. With canary share *s* of active KV blocks, the per-event detection chance is about *s*. This is a fundamental limit of sampling-based detection and an expected RQ2 finding.
2. **Fingerprints are model- and engine-specific.** Every model, engine or dtype change requires recalibration (FR-39 enforces it).
3. **Prefix differential needs to know the hot prefixes**: from configuration, or later from mining gateway logs.
4. **The canary competes for capacity.** Keep the rate within budget and measure it.
