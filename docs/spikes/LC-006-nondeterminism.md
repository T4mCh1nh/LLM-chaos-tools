# Spike LC-006: inference nondeterminism

- Card: [LC-006](../09-backlog.md#lc-006-spike-inference-nondeterminism) · Owner: R3 · Started: 2026-12-14 · Time box: 2 days (about 3 h of GPU time)
- Environment: GPU box A, `vllm/vllm-openai:v0.35.0`, `Qwen/Qwen2.5-1.5B-Instruct` (bf16), prefix caching on ([ADR-0002](../adr/0002-vllm-first-pinned.md))
- Status: **tool and source findings ready, measurement run pending.** The recommendation below is a starting point until [Results](#results) are filled in.
- Tool: [`benchmarks/analysis/nondeterminism.py`](../../benchmarks/analysis/nondeterminism.py) (collector) and [`nondeterminism_stats.py`](../../benchmarks/analysis/nondeterminism_stats.py) (pure statistics, unit-tested)

## Questions

1. At temperature 0, how often does the generated text change between repetitions and across load levels?
2. How large are the per-token logprob deltas (prompt and generated tokens) when nothing is wrong?
3. Does the pinned vLLM offer a batch-invariant mode, what does it cost, and does it remove the variation?
4. Which initial thresholds should the canary use: the C-02 logprob tolerance and the C-01 `minMargin`?

## Findings from the source (vLLM v0.35.0)

Read in the tagged source (`https://github.com/vllm-project/vllm/tree/v0.35.0`, commit `4cc0dd4`) on 2026-12-14.

| Topic | Finding | Evidence |
|---|---|---|
| Batch-invariant mode | `VLLM_BATCH_INVARIANT=1` (default off) | `vllm/envs.py:95`, `:651` |
| What it changes | applied in each worker at start-up: it overrides aten `mm`, `addmm`, `matmul`, `linear`, `bmm`, `softmax`, `log_softmax` and `mean.dim` with batch-invariant kernels, sets NCCL/cuBLAS/inductor settings, turns off AOT compile and disables TF32 | `vllm/v1/worker/gpu_worker.py:1959-1961`, `vllm/model_executor/determinism/batch_invariant.py:1386-1463`, `:1477-1531` |
| Attention backends | backends that do not declare batch invariance are rejected; FlashAttention (our default backend, see LC-005) does, and runs with `max_num_splits=1` | `vllm/v1/attention/backend.py:358-359`, `vllm/v1/attention/backends/flash_attn.py:488-490`, `:922-965` |
| Other effects | disables the all-reduce + RMSNorm fusion; may switch to breakable CUDA graphs without compilation for bf16 models | `vllm/config/vllm.py:232`, `:885-954` |
| Hardware | NVIDIA compute capability ≥ 8.0 (RTX 30/40, A10, L4 qualify); `Qwen/Qwen2.5-1.5B-Instruct` is on the tested list | `docs/features/batch_invariance.md:20-24`, `:130` |
| Cost | the docs only say it "may impact performance"; no number is given, so we measure it | `docs/features/batch_invariance.md:170-171` |
| Reproducibility | the vLLM docs say that in online serving only batch invariance makes results reproducible | `docs/usage/reproducibility.md:3-8` |
| Seed | `--seed` defaults to 0 and cannot be unset in V1; it does not make batched kernels deterministic | `vllm/config/model.py:228-235`, `docs/usage/reproducibility.md:28-33` |
| Probe API | `/v1/chat/completions` accepts `logprobs`, `top_logprobs`, `prompt_logprobs` and `cache_salt` | `vllm/entrypoints/openai/chat_completion/protocol.py:269-270`, `:334`, `:537` |

## Method

- **Prompts:** 100 prompts from a seeded generator (`make_prompts`, seed 0): 25 arithmetic and 25 sorting prompts with one right answer, like the golden set, and 25 fact and 25 open-ended prompts, where near-tied tokens are common. Each run saves them as `prompts.jsonl`.
- **Load levels:** `idle` (no background traffic), `medium` (8 concurrent requests) and `high` (32 concurrent requests). Background requests are long sampled stories with their own `cache_salt`, so the probes share batches of different sizes.
- **Repetitions:** each prompt is sent 10 times per level (3 000 probe requests per run), at temperature 0 with `top_logprobs=2` and `prompt_logprobs=0`.
- **Cache:** by default each probe has a fresh `cache_salt`, so its prefill is recomputed (this is what C-02 measures). A second run with `--cache shared` lets repeated probes hit the prefix cache, which is the path C-03 compares against.
- **Reference:** repetition 0 at `idle`. For every other output the analysis records whether the text differs, the absolute per-token prompt-logprob deltas, the generated-token logprob deltas when the text is the same, and the smallest top-1/top-2 margin of each prompt.

## Procedure (human, on GPU box A)

```bash
make stack-up                     # server with the default settings (LC-004)
# 1. default kernels, salted probes (about 40 min)
uv run python benchmarks/analysis/nondeterminism.py collect --out runs/lc-006/default
# 2. default kernels, probes may hit the prefix cache
uv run python benchmarks/analysis/nondeterminism.py collect --out runs/lc-006/shared --cache shared
# 3. batch-invariant kernels: add VLLM_BATCH_INVARIANT: "1" under vllm.environment in
#    deploy/compose/docker-compose.yml (do not commit it), then restart the stack
make stack-down && make stack-up
uv run python benchmarks/analysis/nondeterminism.py collect --out runs/lc-006/batch-invariant --batch-invariant
make stack-down && git checkout deploy/compose/docker-compose.yml && make stack-up

for r in default shared batch-invariant; do
  uv run python benchmarks/analysis/nondeterminism.py analyze runs/lc-006/$r
done
```

`analyze` writes `summary.json` and `summary.md` into each run folder. Commit the three `summary.md`, `summary.json` and `meta.json` files into `docs/spikes/LC-006-nondeterminism/results/<run>/`, paste the tables below, and compare `load_tokens_per_s` at `high` between run 1 and run 3 to get the cost of batch invariance. Also run `scripts/gpu_check.sh bench` once with batch invariance on, for a throughput number comparable to the LC-003 baseline.

## Results

To be filled in from GPU box A.

| Run | Output change rate idle / medium / high | Prompts changed | Prompt-logprob abs delta p99.9 (high) | Load tok/s (high) |
|---|---|---|---|---|
| default, salted | TBD | TBD | TBD | TBD |
| default, shared cache | TBD | TBD | TBD | TBD |
| batch invariant, salted | TBD | TBD | TBD | TBD |

| Item | Value |
|---|---|
| Largest min top-1/top-2 margin among prompts that changed | TBD |
| Median min margin of stable prompts | TBD |
| Throughput cost of batch invariance (`vllm bench serve`, vs LC-003) | TBD |

## Recommendation (provisional)

`analyze` prints two starting values, and the rules behind them are fixed in `recommend()` so that they can be reviewed:

- **C-02 per-token tolerance:** twice the worst p99.9 absolute prompt-logprob delta across the three load levels of the default run. LC-020 then calibrates the per-probe `mean + k·std` threshold on top of it ([doc 05](../05-canary-detection.md#the-golden-set-builder-high-margin-selection)).
- **C-01 `minMargin`:** 1.5 times the largest minimum margin seen on any prompt whose text changed. The golden-set builder (LC-018) keeps only probes above it. If no prompt changes at all, it falls back to 0.5 nats until more data exists.
- **Batch invariance:** keep the default kernels for the experiments, because the canary has to work on the configuration people actually run. If run 3 shows zero changes at an acceptable cost, use batch invariance as a control condition in the evaluation (LC-051): it separates real corruption from ordinary nondeterminism.

## Open issues

- The results hold for this model, GPU and version only. The golden-set meta file records all three (FR-39), and a change of any of them means re-running this spike.
- Async scheduling is on by default in v0.35.0 (LC-005). It changes batch composition from step to step; the measurement includes it, but does not isolate it.
- TP=2 adds all-reduce nondeterminism. Re-run on box B before LC-046.
