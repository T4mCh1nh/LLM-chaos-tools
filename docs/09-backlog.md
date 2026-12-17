**English** | [Tiếng Việt](vi/09-backlog.md)

# 09 · Backlog (task cards)

Each card is written so that a human **or an AI agent** can execute it: goal, files, acceptance criteria, and notes. To start one in Claude Code, run `/implement-task LC-xxx`. With other tools, use prompt P-01 in the [prompt library](vibe/prompt-library.md).

**Legend.** Size: **S** ≤ 1 day · **M** 2–3 days · **L** about 1 week. Tags: `[design]` means the plan must be approved by R1 before coding. `[spike]` means a time-boxed investigation that ends in a note in `docs/spikes/`. `[human-run]` means it needs privileged or GPU commands that only a human executes.

**Status board.** Track status in GitHub Issues or Projects, one issue per card titled `LC-xxx: <title>`. This file is the specification, not the tracker.

## Index

| Card | Title | M | Owner | Size | Depends on |
|---|---|---|---|---|---|
| LC-001 | Repo tooling & CI | M0 | R1 | S | n/a |
| LC-002 | Docs pipeline & citation check | M0 | R5 | S | n/a |
| LC-003 | GPU host & pinned vLLM baseline | M0 | R2 | M | n/a |
| LC-004 | Local observability stack | M0 | R4 | M | LC-003 |
| LC-005 | Spike: vLLM internals for injection | M0 | R2 | L | LC-003 |
| LC-006 | Spike: inference nondeterminism | M0 | R3 | M | LC-003 |
| LC-007 | Spike: GPU control & node privileges | M0 | R4 | S | LC-003 |
| LC-010 | Experiment spec models + loader | M1 | R1 | M | LC-001, LC-011 |
| LC-011 | Fault base, registry, errors, bit helpers | M1 | R1+R2 | M | LC-001 |
| LC-012 | FCP server factory + client | M1 | R1 | M | LC-011, LC-013 |
| LC-013 | Safety: guard, leases, panic, audit, state file | M1 | R1 | M | LC-001 |
| LC-014 | Orchestrator v1 | M1 | R1 | L | LC-010, LC-012, LC-019 |
| LC-015 | CLI v1 | M1 | R1 | S | LC-014 |
| LC-016 | Gateway proxy + API faults + fake engine | M1 | R4 | L | LC-012 |
| LC-017 | Load generator v1 | M1 | R5 | M | LC-010 |
| LC-018 | Golden set v1 + builder | M1 | R3 | L | LC-006 |
| LC-019 | Canary runner, golden + echo probes, service | M1 | R3 | M | LC-016 (fake engine) |
| LC-020 | Logprob fingerprint probe + calibration | M1 | R3 | M | LC-019 |
| LC-021 | Metrics registry + Grafana dashboard v1 | M1 | R4 | M | LC-004 |
| LC-022 | Node agent v1 (process + GPU hog/memory) | M1 | R4 | M | LC-012, LC-007 |
| LC-023 | M1 integration demo | M1 | R5 | S | LC-014..022, LC-024 |
| LC-024 | Classic baselines B1/B2 + run verdict | M1 | R5 | M | LC-014, LC-021 |
| LC-030 | Engine plugin skeleton + engine image | M2 | R2 | L | LC-005, LC-012 |
| LC-031 | `model.weight_bitflip` | M2 | R2 | M | LC-030 |
| LC-032 | `model.kv_bitflip` | M2 | R2 | L | LC-030 |
| LC-033 | `model.prefix_cache_corrupt` + reset action | M2 | R2 | L | LC-030 |
| LC-034 | `prefix_differential` probe | M2 | R3 | M | LC-019 |
| LC-035 | Detectors (EWMA, CUSUM) + alert rules | M2 | R3 | M | LC-019 |
| LC-036 | `api.request_mutation` | M2 | R4 | S | LC-016 |
| LC-037 | Event sinks + Grafana annotations | M2 | R4 | S | LC-021 |
| LC-038 | Mid-term demo: prefix-cache poisoning | M2 | R5 | M | LC-033, LC-034, LC-035 |
| LC-040 | k3s deployment + images | M3 | R4 | L | LC-030 |
| LC-041 | `infra.network` + `infra.pod_kill` | M3 | R4 | M | LC-040 |
| LC-042 | TP=2 + `comm.straggler` + `comm.allreduce_delay` | M3 | R2 | L | LC-030 |
| LC-043 | `gpu.throttle` | M3 | R4 | S | LC-007, LC-022 |
| LC-044 | Orchestrator v2: timelines, repeats, campaigns | M3 | R1 | M | LC-014 |
| LC-045 | Report generator (HTML + JSON) | M3 | R5 | M | LC-014 |
| LC-046 | `cross_replica` probe | M3 | R3 | M | LC-019 |
| LC-047 | Hardening: crash, panic, soak tests | M3 | R1 | M | LC-033 |
| LC-050 | Campaign runner + harm measurement | M4 | R5 | M | LC-044, LC-045 |
| LC-051 | Run evaluation campaigns (RQ1–RQ3) | M4 | all | L | LC-050 |
| LC-052 | Sensitivity study (RQ4, Could) | M4 | R2 | M | LC-050 |
| LC-053 | Packaging & release | M4 | R1 | M | LC-040 |
| LC-054 | User guide, final docs, capstone reports | M4 | R5 | L | n/a |
| LC-055 | Final demo rehearsal + backup video | M4 | all | S | LC-038 |
| LC-056 | Bilingual docs (EN/VI) | M4 | R5 | M | LC-002 |

---

## M0 · Foundations

### LC-001 · Repo tooling & CI

`M0` · R1 · S

- **Goal:** a repository in which every later card can be linted, type-checked, tested and reviewed automatically.
- **Touches:** `pyproject.toml`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `.importlinter` (or equivalent), `CONTRIBUTING.md`.
- **Acceptance:**
  - `uv sync` and `make lint test` work on a fresh clone. An empty test run is acceptable, using a placeholder `tests/unit/test_smoke.py` that imports `llm_chaos`.
  - CI runs ruff, mypy, pytest (not gpu/k8s) and `make docs-check` on every PR.
  - Import-layer contracts encode the [layering table](03-architecture.md#layering-rules) and fail on a violation.
  - Pre-commit hooks for ruff and end-of-file are pinned to current versions.
  - Branch protection is documented: PR required, 1 review, CI green.
- **Agent notes:** pin the GitHub Action versions. Do not add tools that are not in the tech stack without an ADR.

### LC-002 · Docs pipeline & citation check

`M0` · R5 · S

- **Goal:** the MD → HTML docs build is part of CI, and every reference in doc 01 is verified.
- **Touches:** `scripts/build_docs.py`, `docs/01-background-related-work.md`, CI.
- **Acceptance:** `make docs` and `make docs-check` work. Every ⚠ entry is verified (with a link) or removed. A `docs/references.bib` (or MD list) exists for the reports.
- **Agent notes:** the docs script must stay dependency-light (PEP 723 inline deps). Never hand-edit `docs/site/`.

### LC-003 · GPU host & pinned vLLM baseline

`M0` · R2 · M · `[human-run]`

- **Goal:** a reproducible GPU host running a pinned vLLM with the dev model.
- **Touches:** `docs/10-dev-environment.md`, `docs/adr/0002-vllm-first-pinned.md`, `.env.example`, `scripts/gpu_check.sh`.
- **Acceptance:**
  - Exact versions recorded (driver, CUDA, vLLM image tag or wheel, Python, torch).
  - `Qwen/Qwen2.5-1.5B-Instruct` is served. `curl /v1/chat/completions` works, `/metrics` is scraped, and `prompt_logprobs` plus `cache_salt` work in the completions API (save the sample requests in the spike folder).
  - Baseline throughput is measured with vLLM's own benchmark tool and recorded.
- **Agent notes:** the agent can write the check script and the docs. The human runs everything on the box.

### LC-004 · Local observability stack

`M0` · R4 · M

- **Goal:** `make stack-up` brings up vLLM, Prometheus, Grafana and the DCGM exporter.
- **Touches:** `deploy/compose/`, `deploy/prometheus/`, `deploy/grafana/provisioning/`.
- **Acceptance:** all targets are UP in Prometheus. Grafana has a Prometheus datasource provisioned. The DCGM exporter tag is pinned to match the driver. The draft markers are removed from the compose and Prometheus files. A screenshot of the stack is added to docs 10.

### LC-005 · Spike: vLLM internals for injection

`M0` · R2 · L · `[spike]`

- **Goal:** answer the open questions in [integrations/vllm/README.md](../src/llm_chaos/integrations/vllm/README.md) for the pinned version, with a minimal proof.
- **Deliverables:** `docs/spikes/LC-005-vllm-internals.md`, `docs/adr/0006-engine-plugin-hook.md`, and a throwaway proof plugin in a branch (not merged).
- **Acceptance:**
  - Documents which process `register()` runs in, and how to detect a worker process.
  - Documents the attribute path, shape, dtype and layout of the KV cache tensors per layer (for the default attention backend) and of the weights. The proof prints one KV element and one weight element at a safe point.
  - Documents how to map request → block ids at a safe point, and the prefix-cache block identification approach.
  - Documents the per-step hook point and its behaviour with CUDA graphs.
  - Documents the availability of dev-mode endpoints (`/reset_prefix_cache`, others).
  - Every claim cites `vllm/<path>.py` at the pinned version.
- **Agent notes:** use an Explore subagent to read the vLLM source. Do not guess: write "unknown" if unsure.

### LC-006 · Spike: inference nondeterminism

`M0` · R3 · M · `[spike]` · `[human-run]`

- **Goal:** measure how unstable temperature-0 outputs and logprobs are under load, to size the canary tolerances.
- **Deliverables:** `docs/spikes/LC-006-nondeterminism.md` + a small script in `benchmarks/analysis/`.
- **Acceptance:** for 100 prompts × 3 load levels × 10 repetitions, report the output-change rate and the distribution of per-token logprob deltas. Check whether the pinned vLLM offers a batch-invariant mode and what it costs. Recommend initial thresholds and `minMargin`.

### LC-007 · Spike: GPU control & node privileges

`M0` · R4 · S · `[spike]` · `[human-run]`

- **Goal:** decide whether `gpu.throttle` and `infra.network` are feasible on our hardware.
- **Acceptance:** documents `nvidia-smi -lgc/-rgc/-pl` support and the permissions needed, the container capabilities needed (SYS_ADMIN, NET_ADMIN, host PID), and whether `tc netem` works in the engine's network namespace. Ends with a Go/No-go for LC-043 and LC-041.

---

## M1 · Core + loud faults + canary v1

### LC-010 · Experiment spec models + loader

`M1` · R1 · M · `[design]`

- **Goal:** implement [06-experiment-spec.md](06-experiment-spec.md) as Pydantic models.
- **Touches:** `src/llm_chaos/spec/`, `tests/unit/spec/`, `docs/schema/experiment.v1alpha1.json`.
- **Acceptance:** all `experiments/*.yaml` load. Invalid fixtures (≥ 10: typo field, bad duration, missing control endpoint, ttl < duration, …) fail with field paths. Fault params are validated through the registry. JSON Schema is exported. `dump_resolved` round-trips.
- **Agent notes:** discriminated unions; `extra="forbid"`; camelCase aliases; a Duration annotated type.

### LC-011 · Fault base, registry, errors, bit helpers

`M1` · R1 + R2 · M · `[design]`

- **Goal:** the shared fault model every injector builds on.
- **Touches:** `faults/base.py`, `faults/registry.py`, `faults/bits.py`, `faults/*/params.py` (stubs for every catalog type), `errors.py`.
- **Acceptance:**
  - The registry lists every catalog type with its params model and its injector kind.
  - Entry-point discovery for `llm_chaos.faults` works (test with a dummy package).
  - `bits.py` flips bits for fp32, fp16 and bf16 (bf16 via a uint16 view) by named position or index, returns the undo info, and restores exactly. Property tests run over random arrays.
- **Agent notes:** keep it pure numpy, no torch. Executors adapt torch tensors later.

### LC-012 · FCP server factory + client

`M1` · R1 · M · `[design]`

- **Goal:** implement the [FCP v0 contract](03-architecture.md#fault-control-protocol-fcp-v0).
- **Touches:** `src/llm_chaos/control/`, `tests/integration/control/`.
- **Acceptance:** with a dummy executor: idempotent POST, lease heartbeat, auto-recover on lease expiry (fake clock), DELETE idempotent, panic, 401/403/404/409/422 problem responses, `/metrics` exposed. The client retries idempotent calls.

### LC-013 · Safety: guard, leases, panic, audit, state file

`M1` · R1 · M

- **Touches:** `src/llm_chaos/safety/`, `tests/unit/safety/`.
- **Acceptance:** guard matrix tests (lab mode off or on × target allowed or not). The lease manager uses an injectable clock. The audit log is append-only JSONL with a schema. The state-file round-trip works. 100 % branch coverage on the guard.

### LC-014 · Orchestrator v1

`M1` · R1 · L · `[design]`

- **Goal:** run one experiment with one fault end to end ([orchestrator README](../src/llm_chaos/orchestrator/README.md)).
- **Acceptance:** integration test with the fake engine, in-process FCP and a dummy fault: phases happen in order, abort triggers RECOVER, the controller crash case is covered by leases, and the run directory is complete. `--dry-run` injects nothing.

### LC-015 · CLI v1

`M1` · R1 · S

- **Acceptance:** `validate`, `run`, `inject`, `recover`, `panic`, `faults list`, `spec schema`, with exit codes as in the [CLI README](../src/llm_chaos/cli/README.md). Enable `[project.scripts]` in `pyproject.toml`.

### LC-016 · Gateway proxy + API faults + fake engine

`M1` · R4 · L

- **Goal:** transparent OpenAI-compatible proxy with `api.latency`, `api.error` and `api.stream_cut`, plus a reusable **fake engine** for tests.
- **Touches:** `src/llm_chaos/proxy/`, `src/llm_chaos/faults/api/`, `tests/fakes/fake_engine.py`, `tests/integration/proxy/`.
- **Acceptance:** SSE streaming passthrough is byte-exact. Each fault is tested. Overhead is measured (`slow` test) and meets NFR-03. `X-LLMChaos-Canary` handling works. Metrics are exposed.

### LC-017 · Load generator v1

`M1` · R5 · M

- **Acceptance:** constant, Poisson and burst patterns are seeded and reproducible (the same seed gives the same arrival times and prompt order). `builtin:chat-mix-small` is bundled with its licence noted. `load.jsonl` is written. Reference capture works.

### LC-018 · Golden set v1 + builder

`M1` · R3 · L · `[human-run]` for calibration

- **Goal:** `llmchaos canary build-golden` that implements high-margin selection and calibration ([05](05-canary-detection.md#the-golden-set-builder-high-margin-selection)).
- **Acceptance:** produces `golden-v1.jsonl` (≥ 100 probes after filtering), `fingerprint-v1.jsonl` (≥ 10 passages) and meta files. Under fault-free load at 3 levels, the false-fail rate is 0 over 1 h.

### LC-019 · Canary runner, golden + echo probes, service

`M1` · R3 · M

- **Acceptance:** `golden_exact` and `echo_checksum` probes, comparators (exact, regex, numeric, json), scheduler with jitter, embedded and service modes, metrics as in the [architecture](03-architecture.md#metrics). Integration test: the fake engine in `corrupt` mode drives `pass_ratio` down.

### LC-020 · Logprob fingerprint probe + calibration

`M1` · R3 · M

- **Acceptance:** uses `prompt_logprobs` with `max_tokens=1`, computes the normalised drift, and detects a synthetic drift injected by the fake engine. Calibration stats are stored in the meta file. Fresh compute is forced with a random `cache_salt`.

### LC-021 · Metrics registry + Grafana dashboard v1

`M1` · R4 · M

- **Acceptance:** all metric names are declared in one module and match doc 03. `llmchaos-overview.json` has the two rows "Classic health" and "Canary truth". It loads by provisioning. A screenshot is in the docs.

### LC-022 · Node agent v1

`M1` · R4 · M

- **Acceptance:** an FCP service with `infra.process_kill`, `infra.process_pause`, `gpu.compute_hog` and `gpu.memory_pressure`. Process faults are tested against a dummy child process (CPU only). The GPU faults have a `gpu` test.

### LC-024 · Classic baselines B1/B2 + run verdict

`M1` · R5 · M

- **Goal:** the "classic monitoring" side of a run ([07](07-evaluation-plan.md#baselines-what-classic-monitoring-means)) and the run verdict, so that LC-023 can show `LOUD_DETECTED`. LC-014 left `summary.verdict` as `ABORTED` or `null` for this card.
- **Touches:** `src/llm_chaos/orchestrator/` (a baseline monitor running from STEADY_STATE to VERIFY), `orchestrator/summary.py`, `observability/prometheus.py` if a range query is needed, the orchestrator README, `docs/07-evaluation-plan.md`.
- **Acceptance:** B1 (the engine `GET /health` fails 3× in a row) and B2 (proxy 5xx rate > 5 % over 1 m, or p99 e2e latency > 2× the steady-state p99, through PromQL on `llmchaos_proxy_*`) are evaluated every `evalInterval`. Their alerts go into `events.jsonl` and `summary.json` (`classicAlerts`, with TTD). The verdict is `ABORTED`, `LOUD_DETECTED` (a classic alert fired during the fault) or `SILENT_DETECTED` (only a canary alert fired); without the harm measurement of LC-050, a run where nothing fired stays `null` with a note. Integration test: `api.latency` gives `LOUD_DETECTED`, and a `corrupt` fake engine gives `SILENT_DETECTED`.

### LC-023 · M1 integration demo

`M1` · R5 · S · `[human-run]`

- **Acceptance:** `00-smoke-latency.yaml` gives `LOUD_DETECTED` with no canary alert, and `40-process-kill.yaml` gives `LOUD_DETECTED`. Both run directories are archived in `benchmarks/results/summary/m1/`. A 5-minute demo has been recorded.

---

## M2 · Silent faults

### LC-030 · Engine plugin skeleton + engine image

`M2` · R2 · L · `[design]`

- **Goal:** implement the [engine plugin design](03-architecture.md#engine-plugin-design) as confirmed by ADR-0006.
- **Touches:** `src/llm_chaos/integrations/vllm/`, `deploy/docker/engine.Dockerfile`, `pyproject.toml` entry point, `tests/gpu/vllm/`.
- **Acceptance:** the plugin activates only in workers. There is one FCP server per rank. The safe-point hook drains the command queue. A dummy `model.noop` fault round-trips. Idle overhead is ≤ 1 % throughput (measured). The engine image is built and used by compose.

### LC-031 · `model.weight_bitflip`

`M2` · R2 · M

- **Acceptance:** flips exactly `elements` bits at seeded positions. Recovery restores the bits exactly (parameter checksum before and after). Works with CUDA graphs. Rejects quantized parameters. `10-weight-bitflip.yaml` produces a fingerprint alert.

### LC-032 · `model.kv_bitflip`

`M2` · R2 · L

- **Acceptance:** targets blocks of running requests with `targetRequests` filtering, in once and periodic modes. `status.details` lists the blocks and the requests hit. A GPU test shows output divergence for a targeted canary request.

### LC-033 · `model.prefix_cache_corrupt` + reset action

`M2` · R2 · L · `[design]`

- **Acceptance:** with a hot system prompt, after planting, ≥ 90 % of requests sharing the prefix diverge from the reference, and requests without the prefix do not. The `reset_prefix_cache` recovery action restores correct output. `30-prefix-cache-poison.yaml` runs end to end.

### LC-034 · `prefix_differential` probe

`M2` · R3 · M

- **Acceptance:** A/B requests (no salt vs random `cache_salt`) are compared by text or logprobs within a calibrated tolerance. `prefix_divergence` is exported. No false alerts over 1 h fault-free. The probe detects LC-033 within 30 s at the default interval.

### LC-035 · Detectors (EWMA, CUSUM) + alert rules

`M2` · R3 · M

- **Acceptance:** unit tests on synthetic series with known change points, and a documented detection delay. `for:` debounce works. `deploy/prometheus/rules/llmchaos.rules.yml` is finalised with thresholds taken from calibration.

### LC-036 · `api.request_mutation`

`M2` · R4 · S

- **Acceptance:** `set`, `dropSystemPrompt`, `truncateSystemPrompt` and model swap work. Golden probes via the proxy detect it, and probes `via: engine` do not (negative control documented).

### LC-037 · Event sinks + Grafana annotations

`M2` · R4 · S

- **Acceptance:** inject, recover and alert events show as annotations on the overview dashboard and are tagged with experiment and fault.

### LC-038 · Mid-term demo: prefix-cache poisoning

`M2` · R5 (+ all) · M · `[human-run]`

- **Acceptance:** the [demo script](11-demo-script.md) runs three times in a row without manual fixes, and a backup recording exists.

---

## M3 · Platform & distributed

### LC-040 · k3s deployment + images

`M3` · R4 · L

- **Acceptance:** kustomize base + `k3s-1gpu` overlay. The namespace carries the allowed label. The node agent runs as a DaemonSet with the documented capabilities. ServiceMonitors are in place. `00-smoke-latency` runs against k3s.

### LC-041 · `infra.network` + `infra.pod_kill`

`M3` · R4 · M

- **Acceptance:** netem is applied and fully restored (verified by `tc qdisc show` before and after, including after an agent restart). Pod kill respects the namespace guard.

### LC-042 · TP=2 + `comm.straggler` + `comm.allreduce_delay`

`M3` · R2 · L · `[human-run]`

- **Acceptance:** TP=2 runs on 2 GPUs. The straggler works with CUDA graphs. `allreduce_delay` requires and checks eager mode. `50-tp2-straggler.yaml` gives `LOUD_DETECTED` and the canary stays green.

### LC-043 · `gpu.throttle`

`M3` · R4 · S · only if LC-007 is Go

- **Acceptance:** clocks and power limit are restored after recovery and after an agent crash (state file). The latency effect is measured.

### LC-044 · Orchestrator v2

`M3` · R1 · M · `[design]`

- **Acceptance:** multiple faults on one timeline, `repeat`, and a campaign file (matrix × seeds) producing N run directories plus an index.

### LC-045 · Report generator

`M3` · R5 · M

- **Acceptance:** a self-contained `report.html` (works offline) and `summary.json` as in the [report README](../src/llm_chaos/report/README.md). Verdict logic is unit-tested against the table in doc 07.

### LC-046 · `cross_replica` probe

`M3` · R3 · M

- **Acceptance:** with 2 engines (one per GPU) or 3 (small model), the faulty replica is identified correctly in ≥ 95 % of the weight-flip runs.

### LC-047 · Hardening

`M3` · R1 · M · `[human-run]`

- **Acceptance:** tests that kill the controller during each fault type and confirm auto-recovery within TTL + 10 s; a panic end-to-end test; a 2 h soak with periodic faults and no leaked state.

---

## M4 · Evaluation & release

### LC-050 · Campaign runner + harm measurement

`M4` · R5 · M · `[design]`

- **Acceptance:** implements the harm measures and verdicts of [doc 07](07-evaluation-plan.md). The campaign YAML for the v1 matrix exists. The aggregation script produces the CSV in `benchmarks/results/summary/`.

### LC-051 · Run evaluation campaigns (RQ1–RQ3)

`M4` · all · L · `[human-run]`

- **Acceptance:** every cell has ≥ 5 seeds. Figures 1–5 are generated by scripts. Results and limitations are written up in `docs/capstone/` for the final report.

### LC-052 · Sensitivity study (RQ4, Could)

`M4` · R2 · M

- **Acceptance:** figure 6 with a short analysis.

### LC-053 · Packaging & release

`M4` · R1 · M

- **Acceptance:** builds a wheel. Images are tagged `v0.1.0`. The quickstart is timed ≤ 15 min on a fresh host by someone outside the core dev. CHANGELOG. The license is decided and added.

### LC-054 · User guide, final docs, capstone reports

`M4` · R5 · L

- **Acceptance:** `docs/user-guide.md` exists. All docs are current, and docs-check passes. The capstone reports are assembled following the [capstone mapping](capstone/report-mapping.md).

### LC-055 · Final demo rehearsal + backup video

`M4` · all · S

- **Acceptance:** two full rehearsals with timing. A backup video exists. A fallback plan exists for no network or no GPU.

### LC-056 · Bilingual docs (EN/VI)

`M4` · R5 · M

- **Goal:** the README and the main docs have a Vietnamese version, and a reader can switch between English and Vietnamese both in the Markdown and in the HTML site. English stays the original and the source of truth.
- **Touches:** `README.vi.md`, `docs/vi/`, `scripts/build_docs.py`, the language-switch line at the top of every English page that has a translation, `docs/README.md`.
- **Acceptance:** `README.md`, `docs/README.md`, docs 01–06 and 09 have a Vietnamese version. Every pair starts with a language-switch line that links to the other version. `make docs` also builds `docs/site/vi/`, with a language switch on every page. `make docs-check` passes, and fails on a Vietnamese page with no English original, a missing or wrong switch line, a broken relative link in a Vietnamese page, or a References list that differs from the English one.
- **Agent notes:** keep code, commands, metric names, fault names, card IDs, links and citation keys unchanged in a translation. When you change an English page that has a Vietnamese version, update the translation in the same change or say in the PR that it now lags.
