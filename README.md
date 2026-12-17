**English** | [Tiếng Việt](README.vi.md)

# LLM-Chaos

**Chaos engineering and silent-failure detection for LLM serving.**

LLM-Chaos breaks an LLM inference stack on purpose and measures whether anyone would notice. It flips bits in the KV cache, corrupts shared prefix-cache blocks, slows down GPU collectives, throttles GPUs and kills pods. Its canary subsystem then looks for the failures that matter most and get noticed least: the server keeps answering `200 OK` at normal latency, every dashboard is green, and the answers are wrong.

> **Status: foundations (milestone M0).** The repository has the specs, the safety layer (leases, lab guard, panic, audit log), the CI, the lab observability stack and the tools for the GPU-host spikes. The fault injectors, the canary and the `llmchaos` CLI are not built yet. Every piece of work comes from a task card in [docs/09-backlog.md](docs/09-backlog.md).

This is a one-person project: one developer designs, builds, tests and documents everything, with AI coding agents working under the rules in [AGENTS.md](AGENTS.md).

## Why this project exists

- **GPUs and memory fail silently.** Fleet studies from Google and Meta show that silent data corruption (SDC) happens at scale. LLM serving keeps tens of gigabytes of mutable state on the GPU (weights, KV cache, prefix cache), and nobody checks whether that state is still correct.
- **Classic monitoring watches the wrong signals.** HTTP status, latency and GPU utilisation all stay healthy while the model produces fluent nonsense.
- **Chaos tools stop at the container.** Chaos Mesh, LitmusChaos and Toxiproxy can kill pods and slow down networks. They have no idea what a KV block, a weight shard or an all-reduce is.

## What v1 will do

| Layer | Example faults | Executed by |
|---|---|---|
| API | latency, 5xx, stream cut, silent request mutation | Gateway proxy |
| Infrastructure | process kill/pause, pod kill, network delay/loss | Node agent / k8s actuator |
| GPU | compute contention, memory pressure, clock/power throttle | Node agent |
| Model state | weight bit-flip, KV-cache bit-flip, prefix-cache corruption | vLLM engine plugin |
| Communication | all-reduce delay, straggler rank (TP=2) | vLLM engine plugin |

Detection comes from **canary probes** of five kinds: golden exact-match, logprob fingerprint, prefix-cache differential, cross-replica differential and echo checksum. Their results feed change detectors (threshold, EWMA, CUSUM) and are exported to Prometheus and Grafana.

```mermaid
flowchart LR
  CLI["llmchaos CLI<br/>+ orchestrator"] -- FCP --> PROXY["Gateway proxy"]
  CLI -- FCP --> NODE["Node agent"]
  CLI -- FCP --> PLUGIN["vLLM engine plugin"]
  USERS["Clients / load"] --> PROXY --> VLLM["vLLM"]
  PLUGIN --- VLLM
  CANARY["Canary service"] --> PROXY
  CANARY -. metrics .-> PROM[("Prometheus")] --> GRAF["Grafana"]
  VLLM -. metrics .-> PROM
```

## Progress

| Card | What | State |
|---|---|---|
| LC-001 | Repo tooling, import-layer check, CI | done |
| LC-002 | Docs pipeline (Markdown → HTML) and citation check | done |
| LC-013 | Safety layer: lab guard, TTL leases, panic, audit log, state file | done |
| LC-003 | Pinned vLLM v0.35.0 and the GPU host check | code done, run on the GPU box pending |
| LC-004 | Lab stack: vLLM, DCGM exporter, Prometheus, Grafana | code done, run on the GPU box pending |
| LC-005 | Spike: vLLM internals for injection ([note](docs/spikes/LC-005-vllm-internals.md), [ADR-0006](docs/adr/0006-engine-plugin-hook.md)) | source read, proof run pending |
| LC-006 | Spike: temperature-0 nondeterminism ([note](docs/spikes/LC-006-nondeterminism.md)) | tool done, measurement pending |
| LC-007 | Spike: GPU clock/power control and node privileges ([note](docs/spikes/LC-007-gpu-node-privileges.md)) | tool done, run pending |

"Run pending" means the code and the procedure are written and checked on a laptop, and the numbers come from the GPU box. The [roadmap](docs/08-roadmap.md) has the rest.

## User guide

### What you need

| For | You need |
|---|---|
| Docs, unit tests, the control-plane code | any OS with Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/). On Windows, WSL2 is easiest; plain Windows works without `make` |
| The lab stack and the spikes | a Linux host with an NVIDIA GPU (24 GB recommended), a driver that reports CUDA ≥ 13.2, Docker with the NVIDIA Container Toolkit, root for the privileged checks, about 30 GB of free disk |

Details: [docs/10-dev-environment.md](docs/10-dev-environment.md).

### 1. Install

```bash
git clone https://github.com/T4mCh1nh/LLM-chaos-tools.git llm-chaos && cd llm-chaos
uv sync                      # creates .venv with the control plane and the dev tools (no GPU packages)
uv run pre-commit install    # ruff and file checks on every commit
cp .env.example .env         # then edit it; .env is git-ignored
```

In `.env`, change at least `LLMCHAOS_FCP_TOKEN` and `GRAFANA_ADMIN_PASSWORD`. Keep `LLMCHAOS_LAB_MODE=1` and `LLMCHAOS_ALLOWED_TARGETS` limited to your lab hosts: every injector and every check script refuses to touch a host that is not on that list.

### 2. Everyday commands

| Task | With `make` | Without `make` (plain Windows) |
|---|---|---|
| Lint, types, import layering | `make lint` | `uv run ruff check .` · `uv run ruff format --check .` · `uv run mypy` · `uv run python scripts/check_layers.py` |
| Format and auto-fix | `make fmt` | `uv run ruff format .` · `uv run ruff check --fix .` |
| Unit and integration tests | `make test` | `uv run pytest -m "not gpu and not k8s and not slow"` |
| Timing tests (proxy overhead, Linux only) | `make test-slow` | `uv run pytest -m slow` |
| Coverage gate (lab guard at 100 %) | `make coverage` | see the `coverage` target in the [Makefile](Makefile) |
| Build the HTML docs | `make docs` | `uv run scripts/build_docs.py` |
| Check docs and citations | `make docs-check` | `uv run scripts/build_docs.py --check` · `uv run python scripts/check_citations.py` |

The HTML docs land in `docs/site/`; open `docs/site/index.html` in a browser. Never edit `docs/site/` by hand.

### 3. Check the GPU host (LC-003)

On the GPU box:

```bash
docker pull vllm/vllm-openai:v0.35.0     # the pinned image, about 10 GB
scripts/gpu_check.sh host                # driver, CUDA, Docker, NVIDIA Container Toolkit
scripts/gpu_check.sh image               # vLLM, torch, CUDA and Python inside the image
```

`scripts/gpu_check.sh server` and `bench` then check a running server (API, `prompt_logprobs`, `cache_salt`, prefix-cache hits, metrics) and measure the baseline throughput. The full procedure is in the [LC-003 note](docs/spikes/LC-003-vllm-baseline.md).

### 4. Start the lab stack (LC-004)

```bash
make stack-up                            # vLLM + DCGM exporter + Prometheus + Grafana
docker compose -f deploy/compose/docker-compose.yml --env-file .env ps   # wait for "healthy"
scripts/stack_check.sh                   # every Prometheus target UP, Grafana datasource OK
make stack-down                          # stop it (volumes, including the model cache, are kept)
```

The first start downloads the model and can take several minutes. All ports bind to `127.0.0.1`. From a laptop, open a tunnel and browse:

```bash
ssh -L 3000:localhost:3000 -L 9090:localhost:9090 -L 8000:localhost:8000 <user>@<gpu-box>
```

| URL | What |
|---|---|
| `http://localhost:8000/v1/models` | vLLM OpenAI-compatible API |
| `http://localhost:9090/targets` | Prometheus scrape targets |
| `http://localhost:3000` | Grafana (anonymous view; `admin` + `GRAFANA_ADMIN_PASSWORD` to edit) |

Try a request:

```bash
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-1.5B-Instruct","messages":[{"role":"user","content":"Compute 17*23. Number only."}],"temperature":0}'
```

### 5. Run the spikes

| Spike | Command | Changes the host? |
|---|---|---|
| LC-006 nondeterminism | `uv run python benchmarks/analysis/nondeterminism.py collect --out runs/lc-006/default` then `... analyze runs/lc-006/default` | no, it only sends inference requests |
| LC-007 privileges, inventory | `scripts/node_caps_check.sh read` | no |
| LC-007 privileges, trials | `sudo -E LLMCHAOS_LAB_MODE=1 scripts/node_caps_check.sh try-gpu` (and `try-net`) | **yes**, temporarily: it locks clocks, lowers the power limit or adds a netem delay, and restores them on exit |
| LC-005 proof plugin | see the [LC-005 note](docs/spikes/LC-005-vllm-internals.md#proof-plugin) | no, it only reads tensors |

Every tool writes to `runs/` (git-ignored). Each spike note says which files to commit and which tables to fill in.

### 6. Planned workflow (once M1 lands)

```bash
uv run llmchaos run experiments/30-prefix-cache-poison.yaml   # inject, observe, recover, verify
open runs/<latest>/report.html                               # verdict: detected or silent, and the harm
```

Example experiment specs are in [experiments/](experiments/) and the format in [docs/06-experiment-spec.md](docs/06-experiment-spec.md). This does not work yet: the CLI arrives with LC-015.

### Safety rules

- Faults run only when `LLMCHAOS_LAB_MODE=1` and the target is in `LLMCHAOS_ALLOWED_TARGETS`.
- Every fault has a TTL lease and recovers on its own when the lease expires; `llmchaos panic` (LC-015) recovers everything at once.
- Never point the tool at a production system or a host you do not own.

## Repository layout

```text
llm-chaos/
├── AGENTS.md / CLAUDE.md        # instructions for AI coding agents (read first)
├── src/llm_chaos/               # the Python package; each sub-package has a README contract
├── tests/                       # unit / integration / gpu / k8s
├── experiments/                 # example experiment specs (YAML, v1alpha1)
├── canary-sets/                 # golden probe sets (JSONL)
├── deploy/                      # compose, prometheus, grafana (k8s and images later)
├── benchmarks/                  # evaluation campaigns and analysis scripts
├── scripts/                     # docs build, checks, GPU host and stack checks
└── docs/                        # specs (Markdown = source of truth) + docs/site (HTML)
```

## Documentation

- Markdown, the source of truth: [docs/README.md](docs/README.md)
- HTML site, generated by `make docs`: [docs/site/index.html](docs/site/index.html)

Start with the [project charter](docs/00-project-charter.md), then the [architecture](docs/03-architecture.md) and the [roadmap](docs/08-roadmap.md).

## Working with AI coding agents

| Tool | Reads |
|---|---|
| Any agent (Codex, Gemini, Copilot agent, …) | [AGENTS.md](AGENTS.md), the canonical rules |
| Claude Code | [CLAUDE.md](CLAUDE.md) (imports AGENTS.md) + `.claude/commands/` |
| Cursor | `.cursor/rules/*.mdc` |
| GitHub Copilot | `.github/copilot-instructions.md` |

The workflow is described in [docs/vibe/README.md](docs/vibe/README.md), and the reusable prompts are in [docs/vibe/prompt-library.md](docs/vibe/prompt-library.md). Agents write code and tests; anything privileged or fault-injecting is run by the developer.

## Author

Built and maintained by one developer. The labels R1–R5 in the docs are workstreams (core, engine, detection, platform, evaluation and docs), not people: see the [charter](docs/00-project-charter.md#team-and-workstreams).

## License

To be decided. Apache-2.0 is proposed (see [docs/12-risks.md](docs/12-risks.md#open-decisions)).

## Tóm tắt (tiếng Việt)

LLM-Chaos là công cụ chaos engineering cho hệ thống phục vụ LLM (bắt đầu với vLLM): cố ý gây lỗi ở tầng API, hạ tầng, GPU, trạng thái mô hình (trọng số, KV cache, prefix cache) và giao tiếp đa GPU, rồi dùng **canary probe** để phát hiện lỗi *im lặng*, tức là server vẫn trả `200 OK` đúng hạn nhưng câu trả lời sai. Dự án do một người thực hiện.

Hướng dẫn nhanh:

1. Cài đặt: `uv sync`, `cp .env.example .env`, sửa `LLMCHAOS_FCP_TOKEN` và `GRAFANA_ADMIN_PASSWORD`.
2. Kiểm tra mã: `make lint test` (trên Windows không có `make` thì chạy các lệnh trong bảng ở mục 2).
3. Trên máy GPU: `scripts/gpu_check.sh host` rồi `image`; `make stack-up` rồi `scripts/stack_check.sh`; mở Grafana qua SSH tunnel tại `http://localhost:3000`.
4. Các spike: `benchmarks/analysis/nondeterminism.py` (LC-006), `scripts/node_caps_check.sh` (LC-007, chế độ `try-*` thay đổi máy tạm thời và tự khôi phục), plugin thử nghiệm LC-005.
5. Công cụ chỉ hoạt động khi `LLMCHAOS_LAB_MODE=1` và mục tiêu nằm trong `LLMCHAOS_ALLOWED_TARGETS`. Không bao giờ chạy trên hệ thống production.
