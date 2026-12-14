# LC-003: GPU host and pinned vLLM baseline

- Card: [LC-003](../09-backlog.md#lc-003-gpu-host-pinned-vllm-baseline) · Owner: R2 · Started: 2026-12-14
- Status: **pin proposed, baseline run pending.** The agent part (pin choice, source evidence, check script, sample requests, procedure) is done. A human runs the procedure below on GPU box A and fills in [Results](#results).
- Decision record: [ADR-0002](../adr/0002-vllm-first-pinned.md)

## Questions

1. Which vLLM version do we pin, and which torch, CUDA and Python does it bring?
2. Does the pinned server give us what the canary needs: `/v1/chat/completions`, `prompt_logprobs`, `cache_salt`, prefix caching and Prometheus metrics?
3. What does the GPU host look like (driver, CUDA, Docker, NVIDIA Container Toolkit), and what throughput does the baseline reach?

## Findings from the source (vLLM v0.35.0)

Every line below was read in the tagged source, `https://github.com/vllm-project/vllm/tree/v0.35.0`, on 2026-12-14.

### Q1: the pin

| Item | Value | Evidence |
|---|---|---|
| vLLM | **v0.35.0**, released 2026-12-08, marked Latest | GitHub releases page |
| Image | `vllm/vllm-openai:v0.35.0`, pushed 2026-12-09, about 10.0 GB compressed for amd64 | Docker Hub tag API |
| torch | 2.14.0 | `requirements/cuda.txt:7` |
| CUDA in the image | 13.2.1 (with FlashInfer 0.7.6.post1) | `docker/Dockerfile:25`, `requirements/cuda.txt:13` |
| Python in the image | 3.14 | `docker/Dockerfile:26` |
| Python supported by the wheel | `>=3.11,<3.15` | `pyproject.toml:34` |
| Image entrypoint | `vllm serve`, so the model is the first positional argument | `docker/Dockerfile:1372`, `vllm/entrypoints/cli/serve.py:56-58` |
| Host driver | must report CUDA ≥ 13.2. NVIDIA lists Linux driver ≥ 595.45.04 for CUDA 13.2; 13.x minor-version compatibility starts at 580 | [CUDA 13.2 release notes](https://docs.nvidia.com/cuda/archive/13.2.0/cuda-toolkit-release-notes/index.html) |

Why v0.35.0: it is the latest release at the time of pinning (OD-04 says "latest stable at W1"), so it carries the newest prefix-cache and V1-engine code that the model faults (LC-005, LC-030) will hook. No v0.28 to v0.35 release has a patch release yet. If the baseline run finds a blocking bug, fall back to the previous minor (v0.34.0) and re-run this procedure; do not mix versions.

### Q2: what the canary needs

| Need | At v0.35.0 | Evidence |
|---|---|---|
| `prompt_logprobs` on `/v1/completions` | optional integer field; rejected together with `stream=true` | `vllm/entrypoints/openai/completion/protocol.py:103`, `:585-589` |
| `cache_salt` on `/v1/completions` and `/v1/chat/completions` | string of 1 to 1024 characters that salts the prefix-cache hash | `vllm/entrypoints/openai/completion/protocol.py:241-252`, `vllm/entrypoints/openai/chat_completion/protocol.py:537` |
| Prefix caching | on by default, hashed with sha256 | `vllm/config/cache.py:271`, `:273` |
| `/metrics` | Prometheus endpoint mounted on the API server | `vllm/entrypoints/serve/instrumentator/metrics.py:78` |
| Metric names | `vllm:num_requests_running`, `vllm:kv_cache_usage_perc`, `vllm:prefix_cache_queries`, `vllm:prefix_cache_hits` (counters get `_total` in the exposition) | `vllm/v1/metrics/loggers.py:542`, `:634`, `:676`, `:687` |
| Dev endpoints for recovery | `VLLM_SERVER_DEV_MODE=1` registers the dev routers, including `POST /reset_prefix_cache` (query flags `reset_running_requests`, `reset_external`) | `vllm/envs.py:1578`, `vllm/entrypoints/launchers/api_server/routers.py:46-49`, `vllm/entrypoints/serve/dev/cache/api_router.py:20-42` |
| Benchmark tool | `vllm bench serve`: default backend `openai`, target `127.0.0.1:8000`, endpoint `/v1/completions`, dataset `random` | `vllm/benchmarks/serve.py:1723-1743`, `vllm/benchmarks/datasets/datasets.py:1602-1616`, `:1910-1920` |

Two notes for later cards:

- `vllm/envs.py:651` defines `VLLM_BATCH_INVARIANT` (default off). LC-006 should measure what it costs and whether it removes the nondeterminism the canary has to tolerate.
- `vllm.entrypoints.openai.api_server` is now a deprecated shim that its own warning says will go in v0.37.0 (`vllm/entrypoints/openai/api_server.py`). Launch with `vllm serve` (the image entrypoint) and never import that module.

## Procedure (human, on GPU box A)

Prerequisites: Ubuntu 22.04 or 24.04, a driver that reports CUDA ≥ 13.2 in `nvidia-smi`, Docker with the NVIDIA Container Toolkit, `curl` and `python3`, and about 30 GB of free disk for the image and the model.

```bash
cp .env.example .env                       # VLLM_IMAGE is already the pinned tag
docker pull vllm/vllm-openai:v0.35.0       # about 10 GB compressed
scripts/gpu_check.sh host                  # driver, CUDA, GPUs, Docker, toolkit
scripts/gpu_check.sh image                 # vllm/torch/CUDA/Python inside the image + GPU visibility

# Start the baseline server (the compose stack replaces this in LC-004)
docker run -d --name vllm-baseline --gpus all --ipc=host \
  -p 127.0.0.1:8000:8000 -v hf-cache:/root/.cache/huggingface \
  -e VLLM_SERVER_DEV_MODE=1 \
  vllm/vllm-openai:v0.35.0 Qwen/Qwen2.5-1.5B-Instruct \
  --enable-prefix-caching --gpu-memory-utilization 0.85 --seed 0
docker logs -f vllm-baseline               # wait until it listens on port 8000, then Ctrl-C

scripts/gpu_check.sh server                # API, prompt_logprobs + cache_salt, prefix cache, /metrics
scripts/gpu_check.sh bench                 # vllm bench serve with fixed parameters (a few minutes)
docker stop vllm-baseline                  # when done
```

Run `server` on an idle server: it compares the `vllm:prefix_cache_hits` counter before and after its own requests, so other traffic would add hits.

Each mode writes to `runs/lc-003/<UTC time>/` (git-ignored): `summary.txt`, `versions.env`, `nvidia-smi-q.txt`, the requests sent and the responses received, `metrics.txt`, `server.log` and `bench/bench.json`. The request bodies are versioned in [`LC-003-vllm-baseline/requests/`](LC-003-vllm-baseline/requests/); the script sets the model and a fresh random `cache_salt` at run time.

After the run, commit `summary.txt`, `versions.env` and `bench/bench.json` into a new `LC-003-vllm-baseline/results/` folder, fill in the tables below and in ADR-0002, and paste `summary.txt` into the PR.

### What the script checks

| Mode | Check | Passes when |
|---|---|---|
| host | driver CUDA | `nvidia-smi` reports CUDA ≥ 13.2 |
| host | Docker | the daemon answers `docker version` |
| image | versions | `vllm`, `torch`, `torch.version.cuda` and Python import inside the image and are recorded |
| image | GPU in a container | `nvidia-smi -L` works in the image with `--gpus all` |
| server | models | `/v1/models` lists `VLLM_MODEL` |
| server | chat | `/v1/chat/completions` returns HTTP 200 (the answer to 17 × 23 is recorded, not judged) |
| server | prompt logprobs | `/v1/completions` with `prompt_logprobs=1` and a random `cache_salt` returns per-token prompt logprobs |
| server | prefix cache | the hot-prefix prompt sent twice increases `vllm:prefix_cache_hits` |
| server | salt isolation | the same prompt with a fresh `cache_salt` does not increase it |
| server | metrics | `/metrics` exposes the four metric names above |
| bench | throughput | `vllm bench serve` finishes and saves its JSON |

The script refuses a `VLLM_URL` whose host is not `localhost`, `127.0.0.1` or in `LLMCHAOS_ALLOWED_TARGETS`, and it never changes clocks, power, network or processes. It was exercised on a Windows dev laptop: `host` mode against the real driver, and `server` mode against a local stub server that mimics the endpoints above (all checks passed). Neither replaces the run on the GPU box.

## Results

To be filled in from the run on GPU box A.

| Item | Value |
|---|---|
| Date, operator | TBD |
| Host | TBD (GPU model × count, RAM, OS, kernel) |
| Driver / driver CUDA | TBD |
| Docker / NVIDIA Container Toolkit | TBD |
| Image digest | TBD (`image_digest` in `versions.env`) |
| vLLM / torch / torch CUDA / Python in the image | TBD (expected v0.35.0 / 2.14.0 / 13.2 / 3.14) |
| Attention backend and KV block size | TBD (from `server.log`) |
| `gpu_check.sh server` | TBD (all PASS?) |

Baseline throughput, `vllm bench serve --dataset-name random --random-input-len 512 --random-output-len 128 --num-prompts 200 --max-concurrency 32 --seed 0`:

| Metric | Value |
|---|---|
| Request throughput (req/s) | TBD |
| Output token throughput (tok/s) | TBD |
| Mean / P99 TTFT (ms) | TBD |
| Mean / P99 TPOT (ms) | TBD |

## Open issues

- The image defaults to Python 3.14, while CI tests the control plane on 3.11 and 3.12. The engine image (LC-030) installs `llm-chaos` into that Python 3.14 environment, so LC-030 should add 3.14 to the CI matrix.
- The attention backend and the KV block size are chosen at start-up from the GPU; record them from the log. LC-005 depends on them.
- The procedure assumes a Linux host with root for Docker. If the GPU comes from a rental without Docker, see LC-007 and RK-02.
