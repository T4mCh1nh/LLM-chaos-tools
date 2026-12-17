[English](../09-backlog.md) | **Tiếng Việt**

# 09 · Backlog (thẻ công việc)

Mỗi thẻ được viết sao cho một người **hoặc một AI agent** có thể thực hiện: mục tiêu, các file, tiêu chí nghiệm thu và ghi chú. Để bắt đầu một thẻ trong Claude Code, chạy `/implement-task LC-xxx`. Với các công cụ khác, dùng prompt P-01 trong [prompt library](../vibe/prompt-library.md).

> Bản tiếng Anh là nguồn sự thật. Tiêu đề thẻ trong GitHub Issues vẫn dùng tên tiếng Anh như ở trang [Backlog tiếng Anh](../09-backlog.md).

**Chú giải.** Kích thước: **S** ≤ 1 ngày · **M** 2–3 ngày · **L** khoảng 1 tuần. Tag: `[design]` nghĩa là kế hoạch phải được R1 duyệt trước khi viết code. `[spike]` nghĩa là một cuộc điều tra có giới hạn thời gian, kết thúc bằng một ghi chú trong `docs/spikes/`. `[human-run]` nghĩa là cần các lệnh đặc quyền hoặc lệnh GPU mà chỉ người mới chạy.

**Bảng trạng thái.** Theo dõi trạng thái trong GitHub Issues hoặc Projects, mỗi thẻ một issue với tiêu đề `LC-xxx: <title>`. File này là đặc tả, không phải công cụ theo dõi.

## Mục lục

| Thẻ | Tiêu đề | M | Phụ trách | Kích thước | Phụ thuộc |
|---|---|---|---|---|---|
| LC-001 | Công cụ repo & CI | M0 | R1 | S | n/a |
| LC-002 | Pipeline tài liệu & kiểm tra trích dẫn | M0 | R5 | S | n/a |
| LC-003 | Máy GPU & baseline vLLM được ghim | M0 | R2 | M | n/a |
| LC-004 | Observability stack cục bộ | M0 | R4 | M | LC-003 |
| LC-005 | Spike: nội bộ vLLM phục vụ việc gây lỗi | M0 | R2 | L | LC-003 |
| LC-006 | Spike: tính không tất định của suy luận | M0 | R3 | M | LC-003 |
| LC-007 | Spike: điều khiển GPU & đặc quyền node | M0 | R4 | S | LC-003 |
| LC-010 | Model spec thí nghiệm + loader | M1 | R1 | M | LC-001, LC-011 |
| LC-011 | Fault base, registry, lỗi, hàm hỗ trợ bit | M1 | R1+R2 | M | LC-001 |
| LC-012 | FCP server factory + client | M1 | R1 | M | LC-011, LC-013 |
| LC-013 | Safety: guard, lease, panic, audit, state file | M1 | R1 | M | LC-001 |
| LC-014 | Orchestrator v1 | M1 | R1 | L | LC-010, LC-012, LC-019 |
| LC-015 | CLI v1 | M1 | R1 | S | LC-014 |
| LC-016 | Gateway proxy + lỗi API + fake engine | M1 | R4 | L | LC-012 |
| LC-017 | Load generator v1 | M1 | R5 | M | LC-010 |
| LC-018 | Golden set v1 + builder | M1 | R3 | L | LC-006 |
| LC-019 | Canary runner, probe golden + echo, service | M1 | R3 | M | LC-016 (fake engine) |
| LC-020 | Probe logprob fingerprint + hiệu chỉnh | M1 | R3 | M | LC-019 |
| LC-021 | Registry metric + dashboard Grafana v1 | M1 | R4 | M | LC-004 |
| LC-022 | Node agent v1 (tiến trình + GPU hog/bộ nhớ) | M1 | R4 | M | LC-012, LC-007 |
| LC-023 | Demo tích hợp M1 | M1 | R5 | S | LC-014..022, LC-024 |
| LC-024 | Baseline cổ điển B1/B2 + verdict của run | M1 | R5 | M | LC-014, LC-021 |
| LC-030 | Khung engine plugin + engine image | M2 | R2 | L | LC-005, LC-012 |
| LC-031 | `model.weight_bitflip` | M2 | R2 | M | LC-030 |
| LC-032 | `model.kv_bitflip` | M2 | R2 | L | LC-030 |
| LC-033 | `model.prefix_cache_corrupt` + hành động reset | M2 | R2 | L | LC-030 |
| LC-034 | Probe `prefix_differential` | M2 | R3 | M | LC-019 |
| LC-035 | Detector (EWMA, CUSUM) + luật cảnh báo | M2 | R3 | M | LC-019 |
| LC-036 | `api.request_mutation` | M2 | R4 | S | LC-016 |
| LC-037 | Event sink + annotation Grafana | M2 | R4 | S | LC-021 |
| LC-038 | Demo giữa kỳ: đầu độc prefix cache | M2 | R5 | M | LC-033, LC-034, LC-035 |
| LC-040 | Triển khai k3s + image | M3 | R4 | L | LC-030 |
| LC-041 | `infra.network` + `infra.pod_kill` | M3 | R4 | M | LC-040 |
| LC-042 | TP=2 + `comm.straggler` + `comm.allreduce_delay` | M3 | R2 | L | LC-030 |
| LC-043 | `gpu.throttle` | M3 | R4 | S | LC-007, LC-022 |
| LC-044 | Orchestrator v2: dòng thời gian, lặp, chiến dịch | M3 | R1 | M | LC-014 |
| LC-045 | Bộ sinh báo cáo (HTML + JSON) | M3 | R5 | M | LC-014 |
| LC-046 | Probe `cross_replica` | M3 | R3 | M | LC-019 |
| LC-047 | Gia cố: test crash, panic, soak | M3 | R1 | M | LC-033 |
| LC-050 | Bộ chạy chiến dịch + đo thiệt hại | M4 | R5 | M | LC-044, LC-045 |
| LC-051 | Chạy các chiến dịch đánh giá (RQ1–RQ3) | M4 | all | L | LC-050 |
| LC-052 | Nghiên cứu độ nhạy (RQ4, Could) | M4 | R2 | M | LC-050 |
| LC-053 | Đóng gói & phát hành | M4 | R1 | M | LC-040 |
| LC-054 | Hướng dẫn sử dụng, tài liệu cuối, báo cáo capstone | M4 | R5 | L | n/a |
| LC-055 | Tổng duyệt demo cuối + video dự phòng | M4 | all | S | LC-038 |
| LC-056 | Tài liệu song ngữ (EN/VI) | M4 | R5 | M | LC-002 |

---

## M0 · Nền móng

### LC-001 · Công cụ repo & CI

`M0` · R1 · S

- **Mục tiêu:** một repository trong đó mọi thẻ sau này đều có thể được lint, kiểm tra kiểu, test và review tự động.
- **Chạm tới:** `pyproject.toml`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `.importlinter` (hoặc tương đương), `CONTRIBUTING.md`.
- **Nghiệm thu:**
  - `uv sync` và `make lint test` chạy được trên một bản clone mới. Một lần chạy test rỗng là chấp nhận được, dùng một `tests/unit/test_smoke.py` giữ chỗ để import `llm_chaos`.
  - CI chạy ruff, mypy, pytest (không gồm gpu/k8s) và `make docs-check` trên mọi PR.
  - Các hợp đồng phân tầng import mã hóa [bảng phân tầng](03-architecture.md#layering-rules) và báo lỗi khi bị vi phạm.
  - Các pre-commit hook cho ruff và end-of-file được ghim ở phiên bản hiện tại.
  - Branch protection được ghi lại: bắt buộc PR, 1 review, CI xanh.
- **Ghi chú cho agent:** ghim phiên bản các GitHub Action. Không thêm công cụ ngoài tech stack nếu không có ADR.

### LC-002 · Pipeline tài liệu & kiểm tra trích dẫn

`M0` · R5 · S

- **Mục tiêu:** việc build tài liệu MD → HTML là một phần của CI, và mọi tài liệu tham khảo trong doc 01 đều được kiểm chứng.
- **Chạm tới:** `scripts/build_docs.py`, `docs/01-background-related-work.md`, CI.
- **Nghiệm thu:** `make docs` và `make docs-check` chạy được. Mọi mục ⚠ đều được kiểm chứng (có link) hoặc bị xóa. Có một `docs/references.bib` (hoặc danh sách MD) cho các báo cáo.
- **Ghi chú cho agent:** script tài liệu phải nhẹ dependency (dependency inline theo PEP 723). Không bao giờ sửa tay `docs/site/`.

### LC-003 · Máy GPU & baseline vLLM được ghim

`M0` · R2 · M · `[human-run]`

- **Mục tiêu:** một máy GPU tái lập được, chạy vLLM được ghim phiên bản với mô hình phát triển.
- **Chạm tới:** `docs/10-dev-environment.md`, `docs/adr/0002-vllm-first-pinned.md`, `.env.example`, `scripts/gpu_check.sh`.
- **Nghiệm thu:**
  - Ghi lại phiên bản chính xác (driver, CUDA, tag image hoặc wheel vLLM, Python, torch).
  - `Qwen/Qwen2.5-1.5B-Instruct` được phục vụ. `curl /v1/chat/completions` chạy được, `/metrics` được scrape, và `prompt_logprobs` cùng `cache_salt` hoạt động trong completions API (lưu các request mẫu trong thư mục spike).
  - Throughput nền được đo bằng công cụ benchmark của chính vLLM và được ghi lại.
- **Ghi chú cho agent:** agent có thể viết script kiểm tra và tài liệu. Người chạy mọi thứ trên máy.

### LC-004 · Observability stack cục bộ

`M0` · R4 · M

- **Mục tiêu:** `make stack-up` dựng lên vLLM, Prometheus, Grafana và DCGM exporter.
- **Chạm tới:** `deploy/compose/`, `deploy/prometheus/`, `deploy/grafana/provisioning/`.
- **Nghiệm thu:** mọi target đều UP trong Prometheus. Grafana có datasource Prometheus được provision. Tag của DCGM exporter được ghim khớp với driver. Các dấu nháp được xóa khỏi file compose và Prometheus. Một ảnh chụp màn hình của stack được thêm vào docs 10.

### LC-005 · Spike: nội bộ vLLM phục vụ việc gây lỗi

`M0` · R2 · L · `[spike]`

- **Mục tiêu:** trả lời các câu hỏi mở trong [integrations/vllm/README.md](../../src/llm_chaos/integrations/vllm/README.md) cho phiên bản được ghim, với một bản chứng minh tối thiểu.
- **Sản phẩm:** `docs/spikes/LC-005-vllm-internals.md`, `docs/adr/0006-engine-plugin-hook.md`, và một plugin chứng minh dùng xong bỏ trên một nhánh (không merge).
- **Nghiệm thu:**
  - Ghi lại `register()` chạy trong tiến trình nào, và cách nhận biết một tiến trình worker.
  - Ghi lại đường dẫn thuộc tính, shape, dtype và bố cục của các tensor KV cache theo từng layer (với attention backend mặc định) và của trọng số. Bản chứng minh in ra một phần tử KV và một phần tử trọng số tại một điểm an toàn.
  - Ghi lại cách ánh xạ request → block id tại một điểm an toàn, và cách xác định các block của prefix cache.
  - Ghi lại điểm hook theo từng bước và hành vi của nó với CUDA graph.
  - Ghi lại tính sẵn có của các endpoint dev mode (`/reset_prefix_cache`, và các endpoint khác).
  - Mọi khẳng định đều trích dẫn `vllm/<path>.py` ở phiên bản được ghim.
- **Ghi chú cho agent:** dùng một Explore subagent để đọc mã nguồn vLLM. Đừng đoán: viết "unknown" nếu không chắc.

### LC-006 · Spike: tính không tất định của suy luận

`M0` · R3 · M · `[spike]` · `[human-run]`

- **Mục tiêu:** đo mức bất ổn của output và logprob ở temperature 0 dưới tải, để định cỡ dung sai cho canary.
- **Sản phẩm:** `docs/spikes/LC-006-nondeterminism.md` + một script nhỏ trong `benchmarks/analysis/`.
- **Nghiệm thu:** với 100 prompt × 3 mức tải × 10 lần lặp, báo cáo tỉ lệ output thay đổi và phân phối sai lệch logprob từng token. Kiểm tra xem vLLM được ghim có chế độ bất biến theo batch hay không và chi phí của nó. Đề xuất ngưỡng ban đầu và `minMargin`.

### LC-007 · Spike: điều khiển GPU & đặc quyền node

`M0` · R4 · S · `[spike]` · `[human-run]`

- **Mục tiêu:** quyết định xem `gpu.throttle` và `infra.network` có khả thi trên phần cứng của chúng tôi hay không.
- **Nghiệm thu:** ghi lại mức hỗ trợ `nvidia-smi -lgc/-rgc/-pl` và quyền cần thiết, các capability của container cần thiết (SYS_ADMIN, NET_ADMIN, host PID), và `tc netem` có chạy trong network namespace của engine hay không. Kết thúc bằng một quyết định Go/No-go cho LC-043 và LC-041.

---

## M1 · Lõi + lỗi ồn ào + canary v1

### LC-010 · Model spec thí nghiệm + loader

`M1` · R1 · M · `[design]`

- **Mục tiêu:** cài đặt [06-experiment-spec.md](06-experiment-spec.md) thành các model Pydantic.
- **Chạm tới:** `src/llm_chaos/spec/`, `tests/unit/spec/`, `docs/schema/experiment.v1alpha1.json`.
- **Nghiệm thu:** mọi `experiments/*.yaml` đều nạp được. Các fixture không hợp lệ (≥ 10: trường gõ sai, duration sai, thiếu control endpoint, ttl < duration, …) báo lỗi kèm đường dẫn trường. Params của lỗi được kiểm tra qua registry. JSON Schema được xuất ra. `dump_resolved` đi-về khớp nhau.
- **Ghi chú cho agent:** discriminated union; `extra="forbid"`; alias camelCase; một kiểu Duration có annotation.

### LC-011 · Fault base, registry, lỗi, hàm hỗ trợ bit

`M1` · R1 + R2 · M · `[design]`

- **Mục tiêu:** mô hình lỗi dùng chung mà mọi injector xây dựng dựa trên.
- **Chạm tới:** `faults/base.py`, `faults/registry.py`, `faults/bits.py`, `faults/*/params.py` (stub cho mọi loại trong danh mục), `errors.py`.
- **Nghiệm thu:**
  - Registry liệt kê mọi loại trong danh mục cùng params model và loại injector của nó.
  - Việc khám phá entry point cho `llm_chaos.faults` hoạt động (test với một package giả).
  - `bits.py` lật bit cho fp32, fp16 và bf16 (bf16 qua view uint16) theo vị trí có tên hoặc chỉ số, trả về thông tin hoàn tác, và khôi phục chính xác. Property test chạy trên các mảng ngẫu nhiên.
- **Ghi chú cho agent:** giữ thuần numpy, không torch. Executor sẽ chuyển đổi tensor torch sau.

### LC-012 · FCP server factory + client

`M1` · R1 · M · `[design]`

- **Mục tiêu:** cài đặt [hợp đồng FCP v0](03-architecture.md#fault-control-protocol-fcp-v0).
- **Chạm tới:** `src/llm_chaos/control/`, `tests/integration/control/`.
- **Nghiệm thu:** với một executor giả: POST idempotent, heartbeat lease, tự khôi phục khi lease hết hạn (đồng hồ giả), DELETE idempotent, panic, các response problem 401/403/404/409/422, `/metrics` được mở. Client thử lại các lời gọi idempotent.

### LC-013 · Safety: guard, lease, panic, audit, state file

`M1` · R1 · M

- **Chạm tới:** `src/llm_chaos/safety/`, `tests/unit/safety/`.
- **Nghiệm thu:** test ma trận guard (lab mode tắt hoặc bật × mục tiêu được phép hoặc không). Bộ quản lý lease dùng một đồng hồ có thể tiêm vào. Audit log là JSONL chỉ-ghi-thêm có schema. State file đi-về khớp nhau. Coverage nhánh 100 % cho guard.

### LC-014 · Orchestrator v1

`M1` · R1 · L · `[design]`

- **Mục tiêu:** chạy một thí nghiệm với một lỗi từ đầu tới cuối ([README của orchestrator](../../src/llm_chaos/orchestrator/README.md)).
- **Nghiệm thu:** integration test với fake engine, FCP chạy trong tiến trình và một lỗi giả: các pha diễn ra đúng thứ tự, abort kích hoạt RECOVER, trường hợp controller crash được lease bao phủ, và thư mục run đầy đủ. `--dry-run` không gây lỗi nào.

### LC-015 · CLI v1

`M1` · R1 · S

- **Nghiệm thu:** `validate`, `run`, `inject`, `recover`, `panic`, `faults list`, `spec schema`, với exit code như trong [README của CLI](../../src/llm_chaos/cli/README.md). Bật `[project.scripts]` trong `pyproject.toml`.

### LC-016 · Gateway proxy + lỗi API + fake engine

`M1` · R4 · L

- **Mục tiêu:** proxy tương thích OpenAI trong suốt với `api.latency`, `api.error` và `api.stream_cut`, cùng một **fake engine** dùng lại được cho test.
- **Chạm tới:** `src/llm_chaos/proxy/`, `src/llm_chaos/faults/api/`, `tests/fakes/fake_engine.py`, `tests/integration/proxy/`.
- **Nghiệm thu:** chuyển tiếp SSE streaming chính xác từng byte. Mỗi lỗi đều có test. Chi phí được đo (test `slow`) và đạt NFR-03. Xử lý `X-LLMChaos-Canary` hoạt động. Metric được mở.

### LC-017 · Load generator v1

`M1` · R5 · M

- **Nghiệm thu:** các mẫu constant, Poisson và burst có seed và tái lập được (cùng seed cho cùng thời điểm đến và thứ tự prompt). `builtin:chat-mix-small` được đóng gói kèm, có ghi chú giấy phép. `load.jsonl` được ghi ra. Ghi output tham chiếu hoạt động.

### LC-018 · Golden set v1 + builder

`M1` · R3 · L · `[human-run]` cho phần hiệu chỉnh

- **Mục tiêu:** `llmchaos canary build-golden` cài đặt việc chọn probe biên độ cao và hiệu chỉnh ([05](05-canary-detection.md#the-golden-set-builder-high-margin-selection)).
- **Nghiệm thu:** sinh ra `golden-v1.jsonl` (≥ 100 probe sau khi lọc), `fingerprint-v1.jsonl` (≥ 10 đoạn văn) và các file meta. Dưới tải không lỗi ở 3 mức, tỉ lệ fail giả là 0 trong 1 giờ.

### LC-019 · Canary runner, probe golden + echo, service

`M1` · R3 · M

- **Nghiệm thu:** probe `golden_exact` và `echo_checksum`, comparator (exact, regex, numeric, json), bộ lập lịch có jitter, chế độ nhúng và service, metric như trong [kiến trúc](03-architecture.md#metrics). Integration test: fake engine ở chế độ `corrupt` kéo `pass_ratio` xuống.

### LC-020 · Probe logprob fingerprint + hiệu chỉnh

`M1` · R3 · M

- **Nghiệm thu:** dùng `prompt_logprobs` với `max_tokens=1`, tính độ trôi chuẩn hóa, và phát hiện một độ trôi nhân tạo do fake engine gây ra. Thống kê hiệu chỉnh được lưu trong file meta. Việc tính mới được ép bằng một `cache_salt` ngẫu nhiên.

### LC-021 · Registry metric + dashboard Grafana v1

`M1` · R4 · M

- **Nghiệm thu:** mọi tên metric được khai báo trong một module và khớp với doc 03. `llmchaos-overview.json` có hai hàng "Classic health" và "Canary truth". Nó được nạp bằng provisioning. Có một ảnh chụp màn hình trong tài liệu.

### LC-022 · Node agent v1

`M1` · R4 · M

- **Nghiệm thu:** một dịch vụ FCP với `infra.process_kill`, `infra.process_pause`, `gpu.compute_hog` và `gpu.memory_pressure`. Lỗi tiến trình được test trên một tiến trình con giả (chỉ CPU). Các lỗi GPU có test `gpu`.

### LC-024 · Baseline cổ điển B1/B2 + verdict của run

`M1` · R5 · M

- **Mục tiêu:** phần "giám sát cổ điển" của một run ([07](../07-evaluation-plan.md#baselines-what-classic-monitoring-means)) và verdict của run, để LC-023 có thể cho ra `LOUD_DETECTED`. LC-014 để `summary.verdict` là `ABORTED` hoặc `null` cho thẻ này.
- **Chạm tới:** `src/llm_chaos/orchestrator/` (một bộ theo dõi baseline chạy từ STEADY_STATE đến VERIFY), `orchestrator/summary.py`, `observability/prometheus.py` nếu cần range query, README của orchestrator, `docs/07-evaluation-plan.md`.
- **Nghiệm thu:** B1 (`GET /health` của engine lỗi 3 lần liên tiếp) và B2 (tỉ lệ 5xx của proxy > 5 % trong 1 phút, hoặc p99 latency e2e > 2 lần p99 lúc steady state, qua PromQL trên `llmchaos_proxy_*`) được đánh giá mỗi `evalInterval`. Cảnh báo của chúng được ghi vào `events.jsonl` và `summary.json` (`classicAlerts`, kèm TTD). Verdict là `ABORTED`, `LOUD_DETECTED` (một cảnh báo cổ điển đã bật trong lúc có lỗi) hoặc `SILENT_DETECTED` (chỉ cảnh báo canary bật); khi chưa có phép đo tác hại của LC-050, một run không có cảnh báo nào vẫn để `null` kèm ghi chú. Test tích hợp: `api.latency` cho `LOUD_DETECTED`, và fake engine ở chế độ `corrupt` cho `SILENT_DETECTED`.

### LC-023 · Demo tích hợp M1

`M1` · R5 · S · `[human-run]`

- **Nghiệm thu:** `00-smoke-latency.yaml` cho `LOUD_DETECTED` mà không có cảnh báo canary, và `40-process-kill.yaml` cho `LOUD_DETECTED`. Cả hai thư mục run được lưu trữ trong `benchmarks/results/summary/m1/`. Một buổi demo 5 phút đã được ghi hình.

---

## M2 · Lỗi im lặng

### LC-030 · Khung engine plugin + engine image

`M2` · R2 · L · `[design]`

- **Mục tiêu:** cài đặt [thiết kế engine plugin](03-architecture.md#engine-plugin-design) như ADR-0006 đã xác nhận.
- **Chạm tới:** `src/llm_chaos/integrations/vllm/`, `deploy/docker/engine.Dockerfile`, entry point trong `pyproject.toml`, `tests/gpu/vllm/`.
- **Nghiệm thu:** plugin chỉ kích hoạt trong worker. Có một FCP server cho mỗi rank. Hook tại điểm an toàn xả hết hàng đợi lệnh. Một lỗi giả `model.noop` đi-về trọn vẹn. Chi phí khi rảnh ≤ 1 % throughput (có đo). Engine image được build và dùng bởi compose.

### LC-031 · `model.weight_bitflip`

`M2` · R2 · M

- **Nghiệm thu:** lật đúng `elements` bit tại các vị trí có seed. Khôi phục trả lại các bit chính xác (checksum tham số trước và sau). Chạy được với CUDA graph. Từ chối tham số đã lượng tử hóa. `10-weight-bitflip.yaml` tạo ra một cảnh báo fingerprint.

### LC-032 · `model.kv_bitflip`

`M2` · R2 · L

- **Nghiệm thu:** nhắm vào block của các request đang chạy với bộ lọc `targetRequests`, ở chế độ once và periodic. `status.details` liệt kê các block và request bị trúng. Một test GPU cho thấy output lệch với một request canary bị nhắm tới.

### LC-033 · `model.prefix_cache_corrupt` + hành động reset

`M2` · R2 · L · `[design]`

- **Nghiệm thu:** với một system prompt nóng, sau khi gài lỗi, ≥ 90 % request dùng chung prefix lệch khỏi tham chiếu, còn request không có prefix thì không. Hành động khôi phục `reset_prefix_cache` trả lại output đúng. `30-prefix-cache-poison.yaml` chạy từ đầu tới cuối.

### LC-034 · Probe `prefix_differential`

`M2` · R3 · M

- **Nghiệm thu:** các request A/B (không salt so với `cache_salt` ngẫu nhiên) được so sánh theo văn bản hoặc logprob trong một dung sai đã hiệu chỉnh. `prefix_divergence` được xuất ra. Không có cảnh báo giả trong 1 giờ không lỗi. Probe phát hiện LC-033 trong vòng 30 s ở interval mặc định.

### LC-035 · Detector (EWMA, CUSUM) + luật cảnh báo

`M2` · R3 · M

- **Nghiệm thu:** unit test trên các chuỗi tổng hợp có điểm thay đổi đã biết, và độ trễ phát hiện được ghi lại. Debounce `for:` hoạt động. `deploy/prometheus/rules/llmchaos.rules.yml` được hoàn thiện với các ngưỡng lấy từ hiệu chỉnh.

### LC-036 · `api.request_mutation`

`M2` · R4 · S

- **Nghiệm thu:** `set`, `dropSystemPrompt`, `truncateSystemPrompt` và đổi model hoạt động. Golden probe qua proxy phát hiện được, còn probe `via: engine` thì không (đối chứng âm có ghi lại).

### LC-037 · Event sink + annotation Grafana

`M2` · R4 · S

- **Nghiệm thu:** các sự kiện inject, recover và cảnh báo hiện thành annotation trên dashboard tổng quan và được gắn tag thí nghiệm và lỗi.

### LC-038 · Demo giữa kỳ: đầu độc prefix cache

`M2` · R5 (+ all) · M · `[human-run]`

- **Nghiệm thu:** [kịch bản demo](../11-demo-script.md) chạy ba lần liên tiếp không cần sửa tay, và có một bản ghi hình dự phòng.

---

## M3 · Nền tảng & phân tán

### LC-040 · Triển khai k3s + image

`M3` · R4 · L

- **Nghiệm thu:** kustomize base + overlay `k3s-1gpu`. Namespace mang nhãn cho phép. Node agent chạy dạng DaemonSet với các capability đã ghi lại. Có ServiceMonitor. `00-smoke-latency` chạy được trên k3s.

### LC-041 · `infra.network` + `infra.pod_kill`

`M3` · R4 · M

- **Nghiệm thu:** netem được áp dụng và khôi phục hoàn toàn (kiểm chứng bằng `tc qdisc show` trước và sau, kể cả sau khi agent khởi động lại). Kill pod tôn trọng guard namespace.

### LC-042 · TP=2 + `comm.straggler` + `comm.allreduce_delay`

`M3` · R2 · L · `[human-run]`

- **Nghiệm thu:** TP=2 chạy trên 2 GPU. Straggler chạy được với CUDA graph. `allreduce_delay` yêu cầu và kiểm tra chế độ eager. `50-tp2-straggler.yaml` cho `LOUD_DETECTED` và canary vẫn xanh.

### LC-043 · `gpu.throttle`

`M3` · R4 · S · chỉ khi LC-007 là Go

- **Nghiệm thu:** xung và giới hạn công suất được khôi phục sau khi recover và sau khi agent crash (state file). Tác động lên độ trễ được đo.

### LC-044 · Orchestrator v2

`M3` · R1 · M · `[design]`

- **Nghiệm thu:** nhiều lỗi trên một dòng thời gian, `repeat`, và một file chiến dịch (ma trận × seed) sinh ra N thư mục run cùng một chỉ mục.

### LC-045 · Bộ sinh báo cáo

`M3` · R5 · M

- **Nghiệm thu:** một `report.html` tự chứa (chạy offline) và `summary.json` như trong [README của report](../../src/llm_chaos/report/README.md). Logic kết luận được unit test theo bảng trong doc 07.

### LC-046 · Probe `cross_replica`

`M3` · R3 · M

- **Nghiệm thu:** với 2 engine (mỗi GPU một engine) hoặc 3 (mô hình nhỏ), replica lỗi được xác định đúng trong ≥ 95 % số lần chạy lật bit trọng số.

### LC-047 · Gia cố

`M3` · R1 · M · `[human-run]`

- **Nghiệm thu:** các test kill controller trong lúc từng loại lỗi đang chạy và xác nhận tự khôi phục trong vòng TTL + 10 s; một test panic đầu-cuối; một soak test 2 giờ với lỗi định kỳ và không rò rỉ trạng thái.

---

## M4 · Đánh giá & phát hành

### LC-050 · Bộ chạy chiến dịch + đo thiệt hại

`M4` · R5 · M · `[design]`

- **Nghiệm thu:** cài đặt các thước đo thiệt hại và kết luận của [doc 07](../07-evaluation-plan.md). YAML chiến dịch cho ma trận v1 đã có. Script tổng hợp sinh ra CSV trong `benchmarks/results/summary/`.

### LC-051 · Chạy các chiến dịch đánh giá (RQ1–RQ3)

`M4` · all · L · `[human-run]`

- **Nghiệm thu:** mỗi ô có ≥ 5 seed. Hình 1–5 được sinh bằng script. Kết quả và giới hạn được viết trong `docs/capstone/` cho báo cáo cuối.

### LC-052 · Nghiên cứu độ nhạy (RQ4, Could)

`M4` · R2 · M

- **Nghiệm thu:** hình 6 kèm một phân tích ngắn.

### LC-053 · Đóng gói & phát hành

`M4` · R1 · M

- **Nghiệm thu:** build được wheel. Image được tag `v0.1.0`. Quickstart được một người ngoài nhóm phát triển chính bấm giờ ≤ 15 phút trên một máy mới. Có CHANGELOG. Giấy phép được quyết định và thêm vào.

### LC-054 · Hướng dẫn sử dụng, tài liệu cuối, báo cáo capstone

`M4` · R5 · L

- **Nghiệm thu:** `docs/user-guide.md` tồn tại. Mọi tài liệu đều cập nhật, và docs-check xanh. Các báo cáo capstone được tập hợp theo [capstone mapping](../capstone/report-mapping.md).

### LC-055 · Tổng duyệt demo cuối + video dự phòng

`M4` · all · S

- **Nghiệm thu:** hai lần tổng duyệt đầy đủ có bấm giờ. Có một video dự phòng. Có phương án dự phòng khi không có mạng hoặc không có GPU.

### LC-056 · Tài liệu song ngữ (EN/VI)

`M4` · R5 · M

- **Mục tiêu:** README và các trang tài liệu chính có bản tiếng Việt, và người đọc có thể chuyển giữa tiếng Anh và tiếng Việt cả trong Markdown lẫn trong site HTML. Tiếng Anh vẫn là bản gốc và là nguồn sự thật.
- **Chạm tới:** `README.vi.md`, `docs/vi/`, `scripts/build_docs.py`, dòng chuyển ngôn ngữ ở đầu mỗi trang tiếng Anh có bản dịch, `docs/README.md`.
- **Nghiệm thu:** `README.md`, `docs/README.md`, docs 01–06 và 09 có bản tiếng Việt. Mỗi cặp bắt đầu bằng một dòng chuyển ngôn ngữ link tới phiên bản còn lại. `make docs` cũng build `docs/site/vi/`, với nút chuyển ngôn ngữ trên mọi trang. `make docs-check` xanh, và báo lỗi khi một trang tiếng Việt không có bản gốc tiếng Anh, khi dòng chuyển bị thiếu hoặc sai, khi một trang tiếng Việt có link tương đối hỏng, hoặc khi danh sách References khác với bản tiếng Anh.
- **Ghi chú cho agent:** giữ nguyên code, lệnh, tên metric, tên lỗi, ID thẻ, link và khóa trích dẫn trong bản dịch. Khi sửa một trang tiếng Anh có bản tiếng Việt, cập nhật bản dịch trong cùng thay đổi hoặc ghi rõ trong PR là bản dịch đang lệch.
