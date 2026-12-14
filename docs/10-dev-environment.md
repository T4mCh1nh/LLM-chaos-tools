# 10 · Development environment

## Machines

| Tier | Hardware | Used for |
|---|---|---|
| **Laptop** (everyone) | any OS. Windows users: WSL2 Ubuntu | control-plane code, docs, unit and integration tests (fake engine) |
| **GPU box A** (required by W2) | 1× NVIDIA 24 GB (RTX 3090/4090, A10, L4), ≥ 32 GB RAM, ≥ 200 GB SSD, Ubuntu 22.04/24.04, **root** | vLLM, engine plugin, model faults, the demo |
| **GPU box B** (by W9) | 2× identical 24 GB GPUs in one host | TP=2 communication faults, `cross_replica` |

**Rented GPUs.** Container-style rentals are fine for engine-plugin work, but they usually deny root, `nvidia-smi` clock and power control, `tc` and k8s. Check before paying: `scripts/node_caps_check.sh read` shows in a minute whether you have root, clock and power control, `tc` and netem ([LC-007](spikes/LC-007-gpu-node-privileges.md)). Keep a **booking sheet** for shared GPU time.

## Software baseline

| Component | Version |
|---|---|
| NVIDIA driver / CUDA | a driver that reports CUDA ≥ 13.2 (Linux ≥ 595.45.04), needed by the pinned image; the exact version is recorded by LC-003 |
| Docker + NVIDIA Container Toolkit | latest stable |
| Python | 3.12 (`.python-version`) |
| uv | ≥ 0.5 |
| vLLM | **v0.35.0**, image `vllm/vllm-openai:v0.35.0` (torch 2.14.0, CUDA 13.2.1, Python 3.14 inside the image): [ADR-0002](adr/0002-vllm-first-pinned.md) |
| k3s | M3 only |

## First-time setup (laptop)

```bash
git clone <repo-url> llm-chaos && cd llm-chaos
uv sync                      # creates .venv with dev tools
uv run pre-commit install    # ruff + file hygiene on every commit
cp .env.example .env         # then edit; never commit .env
make lint test               # ruff, mypy, import layering, unit + integration tests
make docs                    # builds docs/site/
```

On Windows without WSL2, `make` is not available. Run the commands inside each Makefile target directly, for example `uv run scripts/build_docs.py`. The repository forces LF line endings through `.gitattributes`, so a Windows checkout with `core.autocrlf=true` still passes `make docs-check`.

## GPU box setup (owner: R2 + R4, LC-003/LC-004)

The full LC-003 procedure, including a plain `docker run` of the baseline server before the compose stack exists, is in the [LC-003 baseline note](spikes/LC-003-vllm-baseline.md). [`scripts/gpu_check.sh`](../scripts/gpu_check.sh) automates the checks. It changes no host settings (clocks, power, network, processes) and writes what it finds to `runs/lc-003/` (git-ignored).

```bash
# 1. Driver, container runtime and the pinned image (LC-003)
cp .env.example .env                          # VLLM_IMAGE is the pinned tag, VLLM_MODEL the dev model
docker pull vllm/vllm-openai:v0.35.0          # about 10 GB compressed
scripts/gpu_check.sh host                     # driver reports CUDA >= 13.2? Docker reachable?
scripts/gpu_check.sh image                    # versions inside the image; GPU visible in a container

# 2. Lab stack (LC-004): vLLM + DCGM exporter + Prometheus + Grafana
docker stop vllm-baseline 2>/dev/null         # frees port 8000 if the LC-003 server still runs
make stack-up
docker compose -f deploy/compose/docker-compose.yml --env-file .env ps   # wait until vllm is healthy
scripts/stack_check.sh                        # every Prometheus target UP, Grafana datasource OK
curl -s localhost:8000/v1/models | jq .
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-1.5B-Instruct","messages":[{"role":"user","content":"Compute 17*23. Number only."}],"temperature":0}'

# 3. Prompt logprobs + cache salt (needed by the canary)
curl -s localhost:8000/v1/completions -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-1.5B-Instruct","prompt":"Water boils at","max_tokens":1,"prompt_logprobs":1,"cache_salt":"probe-123"}'

# 4. All the server checks (API, prompt logprobs, prefix-cache hit, cache_salt isolation, metrics)
#    and the throughput baseline (vllm bench serve inside the container, VLLM_CONTAINER)
scripts/gpu_check.sh server
scripts/gpu_check.sh bench
```

## Lab stack (LC-004)

`make stack-up` starts four containers from [`deploy/compose/docker-compose.yml`](../deploy/compose/docker-compose.yml):

| Service | Image (pinned in `.env`) | Port | What it gives |
|---|---|---|---|
| `vllm` | `VLLM_IMAGE` = `vllm/vllm-openai:v0.35.0` | 8000 | OpenAI API + `/metrics` |
| `dcgm-exporter` | `nvcr.io/nvidia/k8s/dcgm-exporter:4.5.2-4.8.1-ubuntu22.04` | 9400 | GPU utilisation, memory, clocks, power, XID errors |
| `prometheus` | `prom/prometheus:v3.17.0` | 9090 | scrapes `prometheus`, `vllm`, `dcgm` every 5 s; alert rules from `deploy/prometheus/rules/` |
| `grafana` | `grafana/grafana:13.4.0` | 3000 | Prometheus datasource (uid `llmchaos-prometheus`) and the `LLM-Chaos` dashboard folder, both provisioned |

The tags were the latest releases on 2026-12-14. The llm-chaos services (proxy, node agent, engine plugin, canary, controller) have commented-out scrape jobs in `deploy/prometheus/prometheus.yml`; the card that adds each service enables its job.

**Ports bind to `127.0.0.1`** by default (`LLMCHAOS_BIND_ADDR`): Grafana lets anonymous users view, and vLLM dev mode exposes `/reset_prefix_cache`. From your laptop, open an SSH tunnel and browse `http://localhost:3000` (Grafana, user `admin`, password `GRAFANA_ADMIN_PASSWORD` from `.env`) and `http://localhost:9090` (Prometheus):

```bash
ssh -L 3000:localhost:3000 -L 9090:localhost:9090 -L 8000:localhost:8000 <user>@<gpu-box>
```

**DCGM exporter and the driver.** The exporter tag is `<DCGM version>-<exporter version>-<OS>`. DCGM 4.x needs a driver branch it supports, so if the `dcgm-exporter` container exits or `scripts/stack_check.sh` reports no `DCGM_FI_DEV_GPU_UTIL` series, compare the driver recorded by `scripts/gpu_check.sh host` with the [DCGM release notes](https://docs.nvidia.com/datacenter/dcgm/latest/) and set `DCGM_EXPORTER_TAG` in `.env` to a tag that supports it. The check records the driver the exporter sees (`dcgm_driver` in `versions.env`). The profiling metrics (`DCGM_FI_PROF_*`) need `SYS_ADMIN`, which the compose file grants to this container only; on GeForce cards some of them are not available.

`scripts/stack_check.sh` is read-only. It writes to `runs/lc-004/<UTC time>/` and checks:

| Check | Passes when |
|---|---|
| config | `docker compose config` and `promtool check config` accept the files (`scripts/stack_check.sh config` runs only this, also in CI) |
| images | each service has a running container; the image digests are recorded |
| vLLM | `/health` answers |
| Prometheus | ready; **every active target is `up`**; `vllm:num_requests_running` and `DCGM_FI_DEV_GPU_UTIL` have series |
| Grafana | `/api/health` is ok; datasource `llmchaos-prometheus` exists and its health check passes |

After the first successful run, take a screenshot of Prometheus **Status → Targets** and of the Grafana datasource page, save them as `docs/img/lc-004-targets.png` and `docs/img/lc-004-grafana.png`, and link them here. Paste `summary.txt` into the commit message.

Stack screenshot: *to be added from the first run on GPU box A.*

## Models

| Use | Model | Why |
|---|---|---|
| Development and most experiments | `Qwen/Qwen2.5-1.5B-Instruct` | small, fast, Apache-2.0, not gated |
| Demo and generalisation check | `Qwen/Qwen2.5-7B-Instruct` | realistic quality, fits 24 GB in bf16 |
| TP=2 | `Qwen/Qwen2.5-7B-Instruct` | sharded over 2 GPUs |

A newer model family is fine if it is permissively licensed. Record the choice in ADR-0002 and recalibrate the canary sets.

## Environment variables

See [`.env.example`](../.env.example). The important ones:

| Variable | Purpose |
|---|---|
| `LLMCHAOS_LAB_MODE=1` | injectors refuse to act without it |
| `LLMCHAOS_ALLOWED_TARGETS` | host allow-list for the lab guard |
| `LLMCHAOS_FCP_TOKEN` | bearer token for FCP |
| `LLMCHAOS_ENGINE_FCP_PORT_BASE` | engine plugin FCP port = base + rank |
| `VLLM_SERVER_DEV_MODE=1` | enables `/reset_prefix_cache` (**lab only**) |
| `VLLM_IMAGE`, `VLLM_MODEL`, `VLLM_TP_SIZE` | serving stack |

Ports are listed in [03-architecture.md](03-architecture.md#ports).

## Remote development on the GPU box

- VS Code Remote-SSH, or Cursor over SSH. Run AI agents **on the box** so that they see the real environment, but remember the safety rules: agents never run fault commands.
- Use `tmux` for long runs. Write run outputs to `runs/` (git-ignored).
- One person "owns" the stack during a booked slot. Run `llmchaos panic` before you hand the box over.

## k3s (M3, LC-040)

Outline: install k3s → NVIDIA container runtime as the default for containerd → NVIDIA device plugin (or GPU Operator) → `kubectl create ns llmchaos-lab && kubectl label ns llmchaos-lab llmchaos.dev/allowed=true` → `kubectl apply -k deploy/k8s/overlays/k3s-1gpu`. The detailed steps are written by LC-040.

## Troubleshooting log

Add problems and fixes here as you meet them. Use the format **symptom → cause → fix**, and give the date.
