# Canary probe sets

The format is specified in [docs/05-canary-detection.md](../docs/05-canary-detection.md#golden-set-format). In short:

- `*.jsonl`: one probe per line. `kind` decides which fields apply.
- `*.meta.json`: a sidecar for each set. It records the model, the engine version, the dtype, the date and the calibration stats. A probe set **refuses to run** against a target whose model, engine or dtype does not match the meta file.
- `hot-prefixes/*.txt`: production-like shared prefixes (system prompts) used by `prefix_differential` probes and the prefix-cache fault.

Files ending in `.example.jsonl` are hand-written seeds with **no calibrated baselines**. The builder (`llmchaos canary build-golden`, LC-018) produces the real sets, `golden-v1.jsonl` and `fingerprint-v1.jsonl`, together with their meta files.

Rules:

- Keep prompts short and answers verifiable: arithmetic, sorting, copying, exact facts, JSON.
- No copyrighted text in fingerprint passages. Use public-domain text or text the team wrote.
- Never edit a calibrated set by hand. Rebuild it.
