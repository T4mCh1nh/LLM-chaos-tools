[English](../03-architecture.md) | **Tiếng Việt**

# 03 · Kiến trúc

Tài liệu này là **hợp đồng** giữa các package. Nếu code và tài liệu này không khớp, hãy sửa một trong hai trong cùng PR. (Bản tiếng Anh là nguồn sự thật; nếu bản dịch này lệch, bản tiếng Anh đúng.)

## Bối cảnh hệ thống

```mermaid
flowchart LR
  subgraph CP["Control plane (không GPU, không torch)"]
    CLI["llmchaos CLI"] --> ORCH["Orchestrator"]
    ORCH --> SAFE["Safety<br/>lease, guard, audit"]
    ORCH --> REP["Report"]
    ORCH --> LOAD["Load generator"]
    ORCH --> CAN["Canary<br/>(nhúng hoặc service)"]
  end
  subgraph DP["Hệ thống phục vụ được kiểm thử"]
    PROXY["Gateway proxy<br/>lỗi api.*"] --> API["vLLM API server"]
    API --> CORE["vLLM engine core"]
    CORE --> W0["Worker rank 0<br/>+ engine plugin"]
    CORE --> W1["Worker rank 1<br/>+ engine plugin"]
    NODE["Node agent<br/>lỗi infra.* gpu.*"]
  end
  LOAD --> PROXY
  CAN --> PROXY
  ORCH -- "FCP" --> PROXY
  ORCH -- "FCP" --> NODE
  ORCH -- "FCP" --> W0
  ORCH -- "FCP" --> W1
  ORCH -- "k8s API" --> K8S[("Kubernetes")]
  PROM[("Prometheus")] --> GRAF["Grafana"]
  API -. "/metrics" .-> PROM
  CAN -. "/metrics" .-> PROM
  PROXY -. "/metrics" .-> PROM
  DCGM["DCGM exporter"] -. "/metrics" .-> PROM
  ORCH -. "annotation" .-> GRAF
```

## Thành phần

| Thành phần | Package | Tiến trình | Trách nhiệm |
|---|---|---|---|
| CLI | `cli` | shell của người dùng | Điểm vào; nối các package với nhau |
| Orchestrator | `orchestrator` | controller | Chạy các pha của thí nghiệm, gửi heartbeat cho lease, đánh giá giả thuyết và điều kiện hủy, ghi thư mục run |
| Safety | `safety` | mọi tiến trình | Lab guard, TTL lease, panic, audit, state file |
| Fault Control Protocol | `control` | mọi injector | Một API HTTP/JSON duy nhất để gây, xem và khôi phục lỗi |
| Gateway proxy | `proxy` | service riêng | Chuyển tiếp tương thích OpenAI; thực thi lỗi `api.*`; metric gateway truyền thống |
| Node agent | `node_agent` | service riêng (có đặc quyền) | Thực thi lỗi `infra.*` và `gpu.*` trên máy chủ |
| Engine plugin | `integrations/vllm` | **bên trong mỗi vLLM worker** | Thực thi lỗi `model.*` và `comm.*` tại các điểm an toàn |
| k8s actuator | `k8s` | controller | Kill pod, khám phá mục tiêu, guard theo namespace |
| Canary | `canary` | nhúng trong controller, hoặc một service | Probe, comparator, detector, metric |
| Load generator | `loadgen` | controller | Lưu lượng nền và ghi lại output tham chiếu |
| Observability | `observability` | mọi tiến trình | Registry metric, logging, sự kiện, annotation Grafana |
| Report | `report` | controller | `summary.json` + `report.html` |

## Các góc nhìn triển khai

### Lab cục bộ (Docker Compose, M0–M2)

```mermaid
flowchart TB
  subgraph HOST["Máy GPU (Linux / WSL2)"]
    subgraph DOCKER["docker compose: llmchaos-lab"]
      VLLM["vllm :8000<br/>(engine image: + plugin :9410+rank)"]
      PROM["prometheus :9090"]
      GRAF["grafana :3000"]
      DCGM["dcgm-exporter :9400"]
    end
    PROXYP["llmchaos proxy serve<br/>:8080 data, :9401 admin"]
    NODEP["llmchaos node-agent serve :9402"]
    CTRL["llmchaos run …<br/>:9501 metrics"]
    CANS["llmchaos canary serve :9500"]
  end
  CTRL --> PROXYP --> VLLM
  CANS --> PROXYP
```

### Kubernetes (k3s, M3+)

Namespace `llmchaos-lab` mang nhãn `llmchaos.dev/allowed=true`. Nó chứa một Deployment cho engine (vLLM + plugin, GPU), một Deployment cho proxy, một Deployment cho dịch vụ canary, một **DaemonSet** node agent trên các node GPU, và các ServiceMonitor cho kube-prometheus-stack. Controller chạy dưới dạng Job hoặc từ laptop với một kubeconfig.

## Cổng

| Cổng | Dịch vụ | Ghi chú |
|---|---|---|
| 8000 | vLLM OpenAI API + vLLM `/metrics` | |
| 8080 | llm-chaos proxy (đường dữ liệu) | client và canary gọi vào đây |
| 9401 | proxy admin: FCP + `/metrics` | |
| 9402 | node agent: FCP + `/metrics` | |
| 9410 + rank | engine plugin: FCP + `/metrics` | mỗi worker rank một cổng |
| 9500 | dịch vụ canary: `/v1/canary/status` + `/metrics` | |
| 9501 | `/metrics` của controller trong lúc chạy | |
| 9090 / 3000 / 9400 | Prometheus / Grafana / DCGM exporter | |

## Fault Control Protocol (FCP) v0

Mọi injector đều phục vụ API này. Orchestrator chỉ nói chuyện bằng FCP (và k8s API cho `infra.pod_kill`).

| Method | Path | Body → Response |
|---|---|---|
| GET | `/v1/healthz` | → `{"status":"ok","injector":"engine-plugin","version":"0.1.0","rank":0}` |
| GET | `/v1/capabilities` | → `{"faultTypes":["model.weight_bitflip",…],"features":{"cudaGraphs":true,"eager":false}}` |
| POST | `/v1/faults` | `InjectRequest` → `201 FaultRecord` (`200` nếu cùng `id` đã tồn tại) |
| GET | `/v1/faults` | → `[FaultRecord]` |
| GET | `/v1/faults/{id}` | → `FaultRecord` |
| POST | `/v1/faults/{id}/lease` | `{"ttl":"60s"}` → `FaultRecord` |
| DELETE | `/v1/faults/{id}` | → `FaultRecord` với `state=recovered` (idempotent) |
| POST | `/v1/panic` | → `{"recovered":["…"],"failed":[]}` |
| GET | `/metrics` | → văn bản Prometheus (`llmchaos_fault_*`) |

**InjectRequest**

```json
{
  "id": "kv-bitflip-silent/flip-kv/1",
  "type": "model.kv_bitflip",
  "params": {"layers": [8, 9], "tensor": "both", "blocks": {"count": 4}, "elementsPerBlock": 1,
             "bit": "exponent_msb", "targetRequests": "any", "mode": "periodic", "interval": "10s"},
  "ttl": "300s",
  "seed": 7,
  "experiment": "kv-bitflip-silent"
}
```

**FaultRecord**

```json
{
  "id": "kv-bitflip-silent/flip-kv/1",
  "type": "model.kv_bitflip",
  "state": "active",
  "injectedAt": "2027-02-01T10:31:00Z",
  "leaseExpiresAt": "2027-02-01T10:36:00Z",
  "recoveredAt": null,
  "recoveryReason": null,
  "details": {"flips": 8, "blocks": [112, 540, 77, 903], "layers": [8, 9]},
  "error": null
}
```

`state` đi theo [vòng đời lỗi](#fault-lifecycle). `recoveryReason` là `delete`, `ttl` hoặc `panic`. Một fault id khớp `[A-Za-z0-9][A-Za-z0-9._:/-]*` (tối đa 253 ký tự) và không được kết thúc bằng `/lease`; client gửi nó trong path mà không escape.

**Lỗi trả về** dùng RFC 7807 `application/problem+json`, với `type` = `https://llmchaos.dev/problems/<slug>`: 400 `invalid-request` (body sai định dạng) hoặc `fault-rejected` (tham số không hợp lệ, hoặc các kiểm tra trước của executor từ chối) · 401 `unauthorized` · 403 `guard-refused` · 404 `fault-not-found` · 409 `fault-conflict` (id đã tồn tại với một request khác, hoặc gia hạn lease cho một lỗi không còn active hoặc đã hết lease) · 422 `unsupported-fault-type` · 500 `injection-failed` (trạng thái `failed`, đã thử khôi phục) hoặc `recovery-failed` (injector thử lại cho tới khi thành công).

**Ngữ nghĩa**

- `POST` idempotent theo `id`. Một lần thử lại với cùng body trả về `200` và bản ghi hiện có; không bao giờ gây lỗi hai lần.
- Lease bắt đầu ngay trước khi lỗi được áp dụng và bị giới hạn bởi `max_ttl` của loại lỗi. Khi lease hết hạn, injector tự gọi `recover()` và ghi `reason=ttl`. Một yêu cầu khôi phục đến trong lúc lỗi còn đang được áp dụng sẽ chờ việc áp dụng xong.
- `DELETE` trên một lỗi đã được khôi phục trả về `200` với cùng bản ghi.
- Xác thực: `Authorization: Bearer $LLMCHAOS_FCP_TOKEN` trên mọi route trừ `/v1/healthz` và `/metrics` (liveness probe và Prometheus). Mặc định bind vào địa chỉ `127.0.0.1`.
- Dừng một injector sẽ khôi phục mọi lỗi nó còn giữ (reason `panic`).

<a id="fault-lifecycle"></a>

## Vòng đời lỗi

```mermaid
stateDiagram-v2
  [*] --> Requested
  Requested --> Rejected: tham số sai / guard từ chối / không hỗ trợ
  Requested --> Injecting
  Injecting --> Active: đã áp dụng
  Injecting --> Failed: lỗi khi áp dụng
  Active --> Recovering: DELETE / lease hết hạn / panic
  Failed --> Recovering: tự khôi phục (cố gắng tối đa)
  Recovering --> Recovered
  Recovering --> Failed: lỗi khi khôi phục (cảnh báo + thử lại)
  Recovered --> [*]
  Rejected --> [*]
```

## Trình tự một thí nghiệm

```mermaid
sequenceDiagram
  autonumber
  actor U as Kỹ sư
  participant C as Orchestrator
  participant K as Canary
  participant I as Injector (FCP)
  participant P as Prometheus
  U->>C: llmchaos run exp.yaml
  C->>C: kiểm tra spec, lab guard, phân giải seed
  C->>I: GET /v1/healthz, /v1/capabilities
  C->>K: bắt đầu probe + tải
  C->>P: đánh giá giả thuyết steady state
  alt steady state không đạt
    C-->>U: ABORTED (không gây lỗi nào)
  end
  C->>I: POST /v1/faults (ttl, seed)
  I-->>C: 201 FaultRecord(active)
  loop mỗi evalInterval cho tới hết duration
    C->>I: POST /v1/faults/{id}/lease (heartbeat)
    C->>K: đọc trạng thái detector
    C->>P: đánh giá điều kiện hủy
  end
  C->>I: DELETE /v1/faults/{id}
  I-->>C: FaultRecord(recovered)
  C->>C: hành động khôi phục (vd. reset_prefix_cache)
  C->>K: xác nhận canary trở về steady state
  C-->>U: summary + report.html
```

<a id="engine-plugin-design"></a>

## Thiết kế engine plugin

Plugin móc vào vLLM qua **worker extension class** (`--worker-extension-cls`), có hàm `init_worker_extension(worker)` chạy một lần trong mỗi GPU worker. Spike [LC-005](../spikes/LC-005-vllm-internals.md) cho thấy entry point `vllm.general_plugins` không đáng tin cho việc này ở v0.35.0: với start method mặc định `fork`, hàm `register()` của nó không được chạy lại trong các worker. Entry point đó giờ chỉ kiểm tra phiên bản vLLM được ghim. Quyết định: [ADR-0006](../adr/0006-engine-plugin-hook.md).

```mermaid
flowchart TB
  EXT["init_worker_extension(worker)<br/>một lần cho mỗi GPU worker"] --> START["khởi động thread FCP server<br/>port = base + rank"]
  START --> WRAP["bọc worker.execute_model<br/>(hook điểm an toàn + theo dõi block)"]
  FCP["FCP request"] --> QUEUE["hàng đợi lệnh"]
  WRAP --> CHECK{"hàng đợi rỗng?"}
  CHECK -- có --> STEP["chạy bước forward"]
  CHECK -- không --> APPLY["áp dụng/khôi phục lỗi<br/>(phép torch trên trọng số / KV block)"] --> STEP
```

Quy tắc:

- **Điểm an toàn.** Lỗi được áp dụng giữa các bước trên thread của worker và không bao giờ chạy đồng thời với một bước đang chạy hay một lần phát lại graph.
- **CUDA graph.** Khi phát lại graph, code Python bên trong forward pass bị bỏ qua. Các lỗi nằm *bên trong* forward pass (`comm.allreduce_*`, `model.activation_noise`) cần `--enforce-eager`, nếu không executor sẽ từ chối. Các lỗi áp dụng ở ranh giới bước (trọng số, KV, prefix, straggler) chạy được với graph.
- **Không tốn chi phí khi rảnh.** Khi không có lệnh nào trong hàng đợi, hook chỉ tốn một phép kiểm tra rẻ cộng với việc ghi nhận request → block id.
- **Chỉ sửa tại chỗ.** Mọi lần ghi đi vào bộ nhớ hiện có trên CUDA stream hiện tại; tensor không bao giờ được cấp phát lại, và các view KV được tra cứu lúc dùng vì KV cache mở rộng được sẽ dựng lại chúng.
- **Undo log.** Lật bit trọng số lưu `(param, flat_index, original_bits)` và khôi phục chính xác từng bit.
- **Nhắm prefix.** Plugin xác định các block của một request có prompt bắt đầu bằng prefix mục tiêu (so khớp token) tại bước hoàn tất prefill của nó, rồi làm hỏng các block đó. Các request sau có cùng prefix sẽ cache hit vào các block đã bị đầu độc. Khôi phục bằng `POST /reset_prefix_cache` (dev mode của vLLM, chỉ trong lab) sau khi lỗi được giải phóng.

## Pipeline canary

```mermaid
flowchart TB
  SCHED["Scheduler<br/>chu kỳ, jitter, ngân sách"] --> PROBE["Probe<br/>(loại C-01..C-05)"]
  PROBE -- "OpenAI request<br/>X-LLMChaos-Canary: 1" --> TARGET["proxy hoặc engine"]
  TARGET --> PROBE
  PROBE --> CMP["Comparator<br/>exact / json / khoảng cách logprob"]
  CMP --> RES["ProbeResult<br/>ok, score, details"]
  RES --> SIG["Tín hiệu<br/>pass_ratio, logprob_drift,<br/>prefix_divergence, replica_disagreement"]
  SIG --> DET["Detector<br/>threshold / EWMA / CUSUM"]
  DET --> OUT["Metric + cảnh báo + sự kiện"]
```

<a id="layering-rules"></a>

## Quy tắc phân tầng

Mũi tên nghĩa là "được phép import". Mọi thứ không được liệt kê đều bị cấm. `scripts/check_layers.py` (LC-001) mã hóa bảng này và chạy trong `make lint` và CI. **Sửa bảng và script trong cùng một PR.**

| Package | Được import (trong llm_chaos) | Dependency nặng được phép |
|---|---|---|
| `spec` | `faults` (chỉ params và registry) | n/a |
| `faults` (base, registry, `*/params.py`, `bits.py`) | (không có) | numpy |
| executor của `faults/model`, `faults/comm` | `faults` | torch (lazy) |
| `safety` | (không có) | n/a |
| `observability` | (không có) | prometheus_client, httpx |
| `control` | `faults`, `safety`, `observability` | fastapi, httpx |
| `proxy` | `control`, `safety`, `faults`, `observability` | fastapi, httpx |
| `node_agent` | `control`, `safety`, `faults`, `observability` | fastapi; torch chỉ trong subprocess hog |
| `integrations/vllm` | `control`, `safety`, `faults`, `observability` | torch, vllm (lazy) |
| `canary` | `spec`, `observability` | httpx, numpy, fastapi (dịch vụ canary) |
| `loadgen` | `spec`, `observability` | httpx |
| `k8s` | `control`, `safety`, `faults` | kubernetes (lazy) |
| `report` | `spec`, `observability` | n/a |
| `orchestrator` | `spec`, `control`, `safety`, `canary`, `loadgen`, `observability`, `k8s`, `report` | n/a |
| `cli` | mọi thứ | n/a |

Cách phép kiểm tra đọc bảng:

- **Module dùng chung.** Mọi package đều được import chính `llm_chaos`, `llm_chaos.errors` (lớp gốc từ LC-013, các lớp con dùng chung từ LC-011) và `llm_chaos.durations` (kiểu `Duration` dùng bởi params của lỗi, spec và FCP, LC-011). Ba module này không import gì từ các package khác.
- **Dependency nặng.** Tập bị giới hạn là numpy, fastapi, httpx, prometheus_client, torch, vllm và kubernetes. "fastapi" bao gồm cả stack của nó, nên cũng có nghĩa là starlette và uvicorn. "n/a" nghĩa là không dùng gì trong tập này. Các thư viện khác (pydantic, PyYAML, Typer, Rich, thư viện chuẩn) được phép ở mọi nơi.
- **Lazy.** torch, vllm và kubernetes chỉ được import bên trong thân hàm hoặc dưới `if TYPE_CHECKING:`. Import ở mức module, trong thân class, hoặc trong một `if` hay `try` ở mức module đều bị tính là eager và bị báo lỗi.
- **Sub-package.** Các module `faults/*/params.py` theo hàng `faults` (chỉ numpy), kể cả bên trong `faults/model` và `faults/comm`. Trong `node_agent`, torch chỉ được phép trong `node_agent.hog` (tên module sẽ được LC-022 xác nhận).
- **Package mới.** Một package không có trong bảng sẽ bị báo lỗi cho tới khi thêm một hàng ở đây và trong script.

<a id="metrics"></a>

## Metric

Mọi tiến trình llm-chaos đều phục vụ `/metrics` trên cổng admin của nó. Tên metric là hợp đồng ổn định.

| Metric | Kiểu | Label | Phát ra bởi |
|---|---|---|---|
| `llmchaos_fault_active` | gauge | `type`, `name`, `injector` | injector |
| `llmchaos_fault_injections_total` | counter | `type`, `result` (ok, rejected, failed) | injector |
| `llmchaos_fault_recoveries_total` | counter | `type`, `reason` (delete, ttl, panic) | injector |
| `llmchaos_proxy_requests_total` | counter | `route`, `code`, `canary` | proxy |
| `llmchaos_proxy_latency_seconds` | histogram | `route` | proxy |
| `llmchaos_canary_probe_total` | counter | `probe_set`, `kind`, `target`, `outcome` (pass, fail, error) | canary |
| `llmchaos_canary_pass_ratio` | gauge | `probe_set`, `target` | canary |
| `llmchaos_canary_logprob_drift` | gauge | `probe_set`, `target` | canary |
| `llmchaos_canary_prefix_divergence` | gauge | `prefix`, `target` | canary |
| `llmchaos_canary_alert` | gauge (0/1) | `detector`, `target` | canary |
| `llmchaos_canary_latency_seconds` | histogram | `kind` | canary |
| `llmchaos_experiment_phase` | gauge (1 = hiện tại) | `experiment`, `phase` | controller |
| `llmchaos_engine_hook_seconds` | histogram | `rank` | engine plugin |

## Thư mục run

```text
runs/audit.jsonl       # append-only audit of every inject, recover and panic (all runs)
runs/<UTC timestamp>_<experiment>/
  spec.resolved.yaml   # defaults + seed filled in
  targets.json         # resolved injector endpoints (used by panic)
  events.jsonl         # phases, inject/recover, alerts (typed events)
  canary.jsonl         # every ProbeResult
  load.jsonl           # every load request (latency, tokens, status, output hash)
  metrics/*.csv        # Prometheus range-query snapshots
  summary.json         # verdict, TTD, impact
  report.html          # self-contained
```

## Thiết kế bảo mật và an toàn

- **Phòng thủ nhiều lớp:** biến môi trường lab mode + allow-list mục tiêu + (k8s) nhãn namespace + FCP token + bind localhost.
- **Dead-man switch:** lease khiến mọi lỗi đều tạm thời ngay từ thiết kế.
- **Đặc quyền tối thiểu:** chỉ node agent có đặc quyền; engine plugin chạy với quyền của vLLM; control plane không cần quyền gì.
- **Audit:** mọi lần inject, recover và panic đều được ghi vào JSONL chỉ-ghi-thêm (`runs/audit.jsonl`). Định dạng bản ghi nằm trong [README của safety](../../src/llm_chaos/safety/README.md#audit-record-schema-version-1).

## Điểm mở rộng

| Nhóm entry point | Đăng ký | Ví dụ |
|---|---|---|
| `llm_chaos.faults` | loại lỗi → (params model, executor, metadata) | `model.attention_mask_corrupt` của bên thứ ba |
| `llm_chaos.probes` | loại probe → class probe | kiểm tra golden riêng cho một lĩnh vực |
| `vllm.general_plugins` | chỉ kiểm tra phiên bản ghim (`llm_chaos.integrations.vllm.plugin:register`); bản thân plugin được truyền qua `--worker-extension-cls` (ADR-0006) | n/a |
