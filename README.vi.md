[English](README.md) | **Tiếng Việt**

# LLM-Chaos

**Chaos engineering và phát hiện lỗi im lặng cho hệ thống phục vụ LLM.**

LLM-Chaos cố ý làm hỏng một hệ thống suy luận (inference) LLM rồi đo xem có ai nhận ra hay không. Công cụ lật bit trong KV cache (bộ nhớ đệm key/value của attention), làm hỏng các khối prefix cache dùng chung (bộ nhớ đệm phần đầu prompt), làm chậm các phép truyền thông tập thể (collective) giữa GPU, hạ xung GPU và giết pod. Sau đó hệ thống con canary (các yêu cầu thăm dò có đáp án biết trước) đi tìm những lỗi quan trọng nhất nhưng ít bị để ý nhất: server vẫn trả lời `200 OK` với độ trễ bình thường, mọi dashboard đều xanh, nhưng câu trả lời thì sai.

> **Trạng thái: nền móng (milestone M0).** Repository đã có các đặc tả, lớp an toàn (lease, lab guard, panic, audit log), CI, bộ observability cho phòng lab và công cụ cho các spike trên máy GPU. Các injector gây lỗi, canary và CLI `llmchaos` chưa được xây. Mọi phần việc đều xuất phát từ một thẻ công việc trong [docs/vi/09-backlog.md](docs/vi/09-backlog.md).

Đây là dự án một người: một developer thiết kế, xây dựng, kiểm thử và viết tài liệu cho mọi thứ, cùng với các AI coding agent làm việc theo quy tắc trong [AGENTS.md](AGENTS.md).

## Vì sao có dự án này

- **GPU và bộ nhớ hỏng một cách im lặng.** Các nghiên cứu trên đội máy của Google và Meta cho thấy hỏng dữ liệu im lặng (silent data corruption, SDC) xảy ra ở quy mô lớn. Hệ thống phục vụ LLM giữ hàng chục gigabyte trạng thái thay đổi được trên GPU (trọng số, KV cache, prefix cache), và không ai kiểm tra xem trạng thái đó còn đúng hay không.
- **Giám sát truyền thống nhìn sai tín hiệu.** Mã trạng thái HTTP, độ trễ và mức sử dụng GPU đều khỏe mạnh trong khi mô hình sinh ra những câu vô nghĩa nhưng trôi chảy.
- **Công cụ chaos dừng lại ở container.** Chaos Mesh, LitmusChaos và Toxiproxy có thể giết pod và làm chậm mạng. Chúng không biết KV block, weight shard hay all-reduce là gì.

## Phiên bản v1 sẽ làm gì

| Tầng | Ví dụ lỗi | Thực thi bởi |
|---|---|---|
| API | độ trễ, 5xx, cắt stream, sửa request một cách im lặng | Gateway proxy |
| Hạ tầng | kill/pause tiến trình, kill pod, trễ/mất gói mạng | Node agent / k8s actuator |
| GPU | tranh chấp tính toán, áp lực bộ nhớ, giới hạn xung/công suất | Node agent |
| Trạng thái mô hình | lật bit trọng số, lật bit KV cache, làm hỏng prefix cache | vLLM engine plugin |
| Truyền thông | trễ all-reduce, rank chậm (straggler, TP=2) | vLLM engine plugin |

Việc phát hiện dựa trên **canary probe** thuộc năm loại: golden exact-match (so khớp đúng từng ký tự với đáp án chuẩn), logprob fingerprint (dấu vân tay xác suất log), prefix-cache differential (so sánh có/không có prefix cache), cross-replica differential (so sánh giữa các bản sao) và echo checksum. Kết quả của chúng đi vào các bộ phát hiện thay đổi (ngưỡng, EWMA, CUSUM) và được xuất ra Prometheus và Grafana.

```mermaid
flowchart LR
  CLI["llmchaos CLI<br/>+ orchestrator"] -- FCP --> PROXY["Gateway proxy"]
  CLI -- FCP --> NODE["Node agent"]
  CLI -- FCP --> PLUGIN["vLLM engine plugin"]
  USERS["Client / tải"] --> PROXY --> VLLM["vLLM"]
  PLUGIN --- VLLM
  CANARY["Canary service"] --> PROXY
  CANARY -. metrics .-> PROM[("Prometheus")] --> GRAF["Grafana"]
  VLLM -. metrics .-> PROM
```

## Tiến độ

| Thẻ | Nội dung | Tình trạng |
|---|---|---|
| LC-001 | Công cụ repo, kiểm tra phân tầng import, CI | xong |
| LC-002 | Pipeline tài liệu (Markdown → HTML) và kiểm tra trích dẫn | xong |
| LC-013 | Lớp an toàn: lab guard, TTL lease, panic, audit log, state file | xong |
| LC-003 | Ghim vLLM v0.35.0 và kiểm tra máy GPU | code xong, chờ chạy trên máy GPU |
| LC-004 | Lab stack: vLLM, DCGM exporter, Prometheus, Grafana | code xong, chờ chạy trên máy GPU |
| LC-005 | Spike: nội bộ vLLM phục vụ việc gây lỗi ([ghi chú](docs/spikes/LC-005-vllm-internals.md), [ADR-0006](docs/adr/0006-engine-plugin-hook.md)) | đã đọc mã nguồn, chờ chạy bản chứng minh |
| LC-006 | Spike: tính không tất định ở temperature 0 ([ghi chú](docs/spikes/LC-006-nondeterminism.md)) | công cụ xong, chờ đo |
| LC-007 | Spike: điều khiển xung/công suất GPU và quyền trên node ([ghi chú](docs/spikes/LC-007-gpu-node-privileges.md)) | công cụ xong, chờ chạy |

"Chờ chạy" nghĩa là code và quy trình đã được viết và kiểm tra trên laptop, còn số liệu sẽ đến từ máy GPU. Phần còn lại nằm trong [roadmap](docs/08-roadmap.md).

## Hướng dẫn sử dụng

### Bạn cần gì

| Để làm | Bạn cần |
|---|---|
| Tài liệu, unit test, code control plane | hệ điều hành bất kỳ với Python ≥ 3.11 và [uv](https://docs.astral.sh/uv/). Trên Windows, WSL2 là dễ nhất; Windows thuần vẫn chạy được nhưng không có `make` |
| Lab stack và các spike | một máy Linux có GPU NVIDIA (khuyến nghị 24 GB), driver báo CUDA ≥ 13.2, Docker với NVIDIA Container Toolkit, quyền root cho các kiểm tra đặc quyền, khoảng 30 GB đĩa trống |

Chi tiết: [docs/10-dev-environment.md](docs/10-dev-environment.md).

### 1. Cài đặt

```bash
git clone https://github.com/T4mCh1nh/LLM-chaos-tools.git llm-chaos && cd llm-chaos
uv sync                      # creates .venv with the control plane and the dev tools (no GPU packages)
uv run pre-commit install    # ruff and file checks on every commit
cp .env.example .env         # then edit it; .env is git-ignored
```

Trong `.env`, ít nhất hãy đổi `LLMCHAOS_FCP_TOKEN` và `GRAFANA_ADMIN_PASSWORD`. Giữ `LLMCHAOS_LAB_MODE=1` và chỉ để các máy lab của bạn trong `LLMCHAOS_ALLOWED_TARGETS`: mọi injector và mọi script kiểm tra đều từ chối động vào một máy không có trong danh sách đó.

### 2. Lệnh hằng ngày

| Việc | Có `make` | Không có `make` (Windows thuần) |
|---|---|---|
| Lint, kiểu, phân tầng import | `make lint` | `uv run ruff check .` · `uv run ruff format --check .` · `uv run mypy` · `uv run python scripts/check_layers.py` |
| Định dạng và tự sửa | `make fmt` | `uv run ruff format .` · `uv run ruff check --fix .` |
| Unit test và integration test | `make test` | `uv run pytest -m "not gpu and not k8s and not slow"` |
| Test đo thời gian (overhead của proxy, chỉ Linux) | `make test-slow` | `uv run pytest -m slow` |
| Ngưỡng coverage (lab guard ở 100 %) | `make coverage` | xem target `coverage` trong [Makefile](Makefile) |
| Build tài liệu HTML | `make docs` | `uv run scripts/build_docs.py` |
| Kiểm tra tài liệu và trích dẫn | `make docs-check` | `uv run scripts/build_docs.py --check` · `uv run python scripts/check_citations.py` |

Tài liệu HTML nằm trong `docs/site/`; mở `docs/site/index.html` (tiếng Anh) hoặc `docs/site/vi/index.html` (tiếng Việt) trong trình duyệt. Không bao giờ sửa tay `docs/site/`.

### 3. Kiểm tra máy GPU (LC-003)

Trên máy GPU:

```bash
docker pull vllm/vllm-openai:v0.35.0     # the pinned image, about 10 GB
scripts/gpu_check.sh host                # driver, CUDA, Docker, NVIDIA Container Toolkit
scripts/gpu_check.sh image               # vLLM, torch, CUDA and Python inside the image
```

Sau đó `scripts/gpu_check.sh server` và `bench` kiểm tra một server đang chạy (API, `prompt_logprobs`, `cache_salt`, prefix-cache hit, metric) và đo throughput nền. Quy trình đầy đủ nằm trong [ghi chú LC-003](docs/spikes/LC-003-vllm-baseline.md).

### 4. Khởi động lab stack (LC-004)

```bash
make stack-up                            # vLLM + DCGM exporter + Prometheus + Grafana
docker compose -f deploy/compose/docker-compose.yml --env-file .env ps   # wait for "healthy"
scripts/stack_check.sh                   # every Prometheus target UP, Grafana datasource OK
make stack-down                          # stop it (volumes, including the model cache, are kept)
```

Lần khởi động đầu tiên sẽ tải mô hình và có thể mất vài phút. Mọi cổng chỉ bind vào `127.0.0.1`. Từ laptop, mở một SSH tunnel rồi duyệt:

```bash
ssh -L 3000:localhost:3000 -L 9090:localhost:9090 -L 8000:localhost:8000 <user>@<gpu-box>
```

| URL | Nội dung |
|---|---|
| `http://localhost:8000/v1/models` | API tương thích OpenAI của vLLM |
| `http://localhost:9090/targets` | Các scrape target của Prometheus |
| `http://localhost:3000` | Grafana (xem ẩn danh; `admin` + `GRAFANA_ADMIN_PASSWORD` để sửa) |

Thử một request:

```bash
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-1.5B-Instruct","messages":[{"role":"user","content":"Compute 17*23. Number only."}],"temperature":0}'
```

### 5. Chạy các spike

| Spike | Lệnh | Có thay đổi máy không? |
|---|---|---|
| LC-006 tính không tất định | `uv run python benchmarks/analysis/nondeterminism.py collect --out runs/lc-006/default` rồi `... analyze runs/lc-006/default` | không, chỉ gửi request suy luận |
| LC-007 quyền, kiểm kê | `scripts/node_caps_check.sh read` | không |
| LC-007 quyền, chạy thử | `sudo -E LLMCHAOS_LAB_MODE=1 scripts/node_caps_check.sh try-gpu` (và `try-net`) | **có**, tạm thời: khóa xung, hạ giới hạn công suất hoặc thêm độ trễ netem, rồi khôi phục khi thoát |
| LC-005 plugin chứng minh | xem [ghi chú LC-005](docs/spikes/LC-005-vllm-internals.md#proof-plugin) | không, chỉ đọc tensor |

Mọi công cụ đều ghi vào `runs/` (git bỏ qua). Mỗi ghi chú spike nói rõ file nào cần commit và bảng nào cần điền.

### 6. Quy trình dự kiến (khi M1 hoàn thành)

```bash
uv run llmchaos run experiments/30-prefix-cache-poison.yaml   # inject, observe, recover, verify
open runs/<latest>/report.html                               # verdict: detected or silent, and the harm
```

Các spec thí nghiệm mẫu nằm trong [experiments/](experiments/) và định dạng nằm trong [docs/vi/06-experiment-spec.md](docs/vi/06-experiment-spec.md). Phần này chưa chạy được: CLI sẽ có cùng LC-015.

### Quy tắc an toàn

- Lỗi chỉ được gây ra khi `LLMCHAOS_LAB_MODE=1` và mục tiêu nằm trong `LLMCHAOS_ALLOWED_TARGETS`.
- Mọi lỗi đều có một TTL lease (hợp đồng thuê có thời hạn) và tự khôi phục khi lease hết hạn; `llmchaos panic` (LC-015) khôi phục tất cả cùng lúc.
- Không bao giờ trỏ công cụ vào hệ thống production hoặc một máy không thuộc quyền của bạn.

## Cấu trúc repository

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

Bản tiếng Việt của tài liệu nằm trong `docs/vi/` (README là `README.vi.md`); bản tiếng Anh là bản gốc.

## Tài liệu

- Markdown, nguồn sự thật: [docs/vi/README.md](docs/vi/README.md) (tiếng Anh: [docs/README.md](docs/README.md))
- Site HTML, sinh bởi `make docs`: [docs/site/vi/index.html](docs/site/vi/index.html)

Hãy bắt đầu với [project charter](docs/00-project-charter.md), rồi [kiến trúc](docs/vi/03-architecture.md) và [roadmap](docs/08-roadmap.md).

## Làm việc với AI coding agent

| Công cụ | Đọc |
|---|---|
| Agent bất kỳ (Codex, Gemini, Copilot agent, …) | [AGENTS.md](AGENTS.md), bộ quy tắc chuẩn |
| Claude Code | [CLAUDE.md](CLAUDE.md) (import AGENTS.md) + `.claude/commands/` |
| Cursor | `.cursor/rules/*.mdc` |
| GitHub Copilot | `.github/copilot-instructions.md` |

Quy trình được mô tả trong [docs/vibe/README.md](docs/vibe/README.md), và các prompt dùng lại nằm trong [docs/vibe/prompt-library.md](docs/vibe/prompt-library.md). Agent viết code và test; mọi thứ cần đặc quyền hoặc gây lỗi đều do developer chạy.

## Tác giả

Do một developer xây dựng và duy trì. Các nhãn R1–R5 trong tài liệu là các mảng công việc (core, engine, phát hiện, nền tảng, đánh giá và tài liệu), không phải người: xem [charter](docs/00-project-charter.md#team-and-workstreams).

## Giấy phép

Chưa quyết định. Đề xuất Apache-2.0 (xem [docs/12-risks.md](docs/12-risks.md#open-decisions)).
