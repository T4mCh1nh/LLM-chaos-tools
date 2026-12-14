---
description: Scaffold a new canary probe kind
argument-hint: probe_kind (snake_case)
---

Add canary probe kind **$ARGUMENTS**.

Read first: `AGENTS.md`, `docs/05-canary-detection.md`, `src/llm_chaos/canary/README.md`, `canary-sets/README.md`.

Plan (wait for my approval):

1. The record fields for the probe set. Update the "Golden set format" table in doc 05.
2. The probe class and its comparator. The verdict is **content-based only**, and HTTP errors are `outcome=error`.
3. The signal it feeds (`pass_ratio`, `logprob_drift`, `prefix_divergence`, `replica_disagreement` or a new one). A new signal also needs a metric in doc 03 and in the metrics registry.
4. Tests with the fake engine: a healthy mode passes, a corrupted mode fails, and nondeterministic noise within tolerance passes.
5. An overhead estimate (tokens per probe) added to the probe table in doc 05.
6. An example record in `canary-sets/*.example.jsonl`.
