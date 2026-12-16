[English](../06-experiment-spec.md) | **Tiếng Việt**

# 06 · Đặc tả thí nghiệm (`llmchaos.dev/v1alpha1`)

> Trạng thái: đã được LC-010 cài đặt (`llm_chaos.spec`). JSON Schema là [`docs/schema/experiment.v1alpha1.json`](../schema/experiment.v1alpha1.json), được sinh ra từ các model (một test sẽ báo lỗi khi nó cũ; làm mới bằng `LLMCHAOS_UPDATE_SCHEMA=1 uv run pytest tests/unit/spec`). Các file trong `experiments/` là fixture nghiệm thu, nên hãy sửa tài liệu này và các file đó cùng nhau. Tên trường viết camelCase và giá trị enum viết snake_case.

## Khung

```yaml
apiVersion: llmchaos.dev/v1alpha1
kind: Experiment
metadata:
  name: <dns-label>                 # [a-z0-9-], ≤ 63 chars
  description: <text>
  labels: {<k>: <v>}
spec:
  seed: <int>                       # optional; generated and recorded if missing
  targets: {...}
  load: {...}                       # optional
  canary: {...}                     # optional, but required for silent-fault experiments
  steadyState: {...}
  faults: [...]
  abort: [...]                      # optional
  recovery: {...}
  report: {...}
```

## Thời lượng

Một chuỗi có đơn vị: `500ms`, `30s`, `5m`, `1h`. Được phân tích thành `timedelta`. Số trần (không đơn vị) bị từ chối.

## `targets`

| Trường | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `engine.kind` | `vllm` | có | v1 chỉ có `vllm` |
| `engine.baseUrl` | URL | có | base URL tương thích OpenAI |
| `engine.model` | string | có | tên mô hình được phục vụ |
| `engine.control` | list[URL] | cho lỗi model và comm | FCP của engine plugin, mỗi rank một URL, theo thứ tự rank |
| `proxy.baseUrl` / `proxy.control` | URL | cho lỗi api hoặc `via: proxy` | |
| `node.control` | URL | cho lỗi infra và gpu | |
| `k8s.namespace` / `k8s.selector` | string | cho `infra.pod_kill` | namespace phải mang nhãn cho phép |
| `prometheus.url` | URL | nếu có dùng `promql` | |
| `grafana.url` / `grafana.annotate` | URL / bool | không | annotation cần `GRAFANA_API_TOKEN` |

Mọi host đều phải qua được lab guard (`LLMCHAOS_ALLOWED_TARGETS`).

## `load`

| Trường | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `pattern` | `constant`, `poisson`, `burst` | `poisson` | |
| `rps` | float | 2 | tần suất trung bình |
| `burst` | `{on, off, multiplier}` | n/a | bắt buộc với `burst`, bị từ chối trong các trường hợp khác; `multiplier` > 1 |
| `dataset` | `builtin:<name>` hoặc một đường dẫn | `builtin:chat-mix-small` | JSONL gồm các `{messages}` |
| `systemPrompt` | đường dẫn | không có | gắn vào đầu mọi request (tạo ra một prefix nóng) |
| `maxTokens` | int | 128 | |
| `stream` | bool | true | |
| `captureReference` | bool | false | lưu output trong steady state để đo độ lệch |

## `canary`

| Trường | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `mode` | `embedded` hoặc `external` | `embedded` | `external` đọc một dịch vụ canary có sẵn (khi đó `url` là bắt buộc); `embedded` cần ít nhất một bộ probe |
| `via` | `proxy` hoặc `engine` | `proxy` | `proxy` là đầu-cuối; `engine` đi vòng qua gateway |
| `hotPrefixes` | list[path] | [] | dùng bởi `prefix_differential` |
| `probeSets[]` | `{ref, kind, interval}` | n/a | `kind` chọn những bản ghi nào của bộ được dùng |
| `detectors[]` | `{name, kind, signal, params, for}` | n/a | kind: `threshold`, `ewma`, `cusum`; signal: `pass_ratio`, `logprob_drift`, `prefix_divergence`, `replica_disagreement`. `params` tùy theo kind: `threshold` nhận đúng một trong `above`, `below`; `ewma` nhận `alpha` (0–1] và một trong `above`, `below`; `cusum` nhận `k` ≥ 0 và `h` > 0. Tên phải duy nhất |
| `budget.maxTokensPerMinute` | int | không giới hạn | |

## `steadyState`

| Trường | Kiểu | Mặc định |
|---|---|---|
| `duration` | duration | `60s` |
| `evalInterval` | duration | `5s` |
| `hypotheses[]` | Condition | ít nhất 1 |

**Condition** (cũng dùng bởi `abort`):

```yaml
- name: canary-healthy
  canary: pass_ratio            # exactly one of: canary (signal name) | promql (query string)
  op: ">="                      # one of < <= > >= == !=
  value: 0.95
  for: 15s                      # optional: must hold continuously this long
```

Một giả thuyết đứng vững khi điều kiện đúng tại **mọi** lần đánh giá trong cửa sổ, hoặc trong khoảng `for` cuối cùng khi `for` được đặt.

## `faults[]`

| Trường | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `name` | string | có | duy nhất trong thí nghiệm |
| `type` | loại lỗi | có | xem [danh mục lỗi](04-fault-catalog.md) |
| `injector` | `proxy`, `node`, `engine`, `k8s` | có | phải thực thi được `type` (kiểm tra ở PRECHECK qua `/v1/capabilities`) |
| `start` | duration | có | độ lệch tính từ **lúc kết thúc steady state** |
| `duration` | duration | không | bỏ trống với lỗi tức thời (kill) |
| `ttl` | duration | có | lease. Phải ≥ `duration` và ≤ `max_ttl` của lỗi |
| `params` | object | có | được kiểm tra theo params model của lỗi |
| `repeat` | `{count, every}` | không | v2 (LC-044); v1 từ chối |

## `abort[]`

Một danh sách Condition. Khi bất kỳ điều kiện nào đúng, orchestrator nhảy sang RECOVER và đánh dấu lần chạy là `ABORTED`.

## `recovery`

| Trường | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `actions` | danh sách gồm `reset_prefix_cache`, `restart_engine` | [] | chạy sau khi mọi lỗi đã được khôi phục |
| `verify` | duration | `60s` | các giả thuyết steady state phải đứng vững trở lại trong khoảng thời gian này |

## `report`

| Trường | Kiểu | Mặc định |
|---|---|---|
| `formats` | danh sách gồm `html`, `json` | `[html, json]` |
| `snapshot` | danh sách `{name, promql}` | bộ có sẵn (tỉ lệ lỗi, p99, pass ratio, drift) |

## Quy tắc kiểm tra (ngoài kiểu dữ liệu)

`parse_experiment` báo **mọi** vấn đề cùng lúc, mỗi vấn đề kèm đường dẫn trường và, nếu là file, số dòng: `experiments/x.yaml:31: spec.faults.0.ttl: ttl must be at least the fault's duration`.

1. Mỗi `injector` của lỗi có endpoint tương ứng: `targets.proxy.control`, `targets.node.control`, `targets.engine.control` (không rỗng) hoặc `targets.k8s`.
2. `type` là một loại lỗi đã đăng ký, `injector` là injector thực thi nó, và `params` hợp lệ theo params model của nó. Params đã phân giải (điền giá trị mặc định) thay thế params được viết ra.
3. Lỗi nằm vừa trong lease của nó: `duration ≤ ttl ≤ max_ttl` của loại lỗi. Lease bắt đầu khi gây lỗi, nên `start` không bị tính vào.
4. Tên lỗi là duy nhất. `repeat` bị từ chối cho tới orchestrator v2 (LC-044).
5. Probe `prefix_differential` cần `canary.hotPrefixes`. (Một `prefixRef` bên trong bộ probe được canary đọc, LC-034.)
6. Điều kiện `promql` và `report.snapshot` cần `targets.prometheus`; điều kiện `canary` cần một mục `canary`; `canary.via: proxy` cần `targets.proxy`.
7. Trường không xác định là lỗi (không có lỗi gõ nhầm im lặng).

Được kiểm tra sau, ở PRECHECK (LC-014), vì cần hệ thống đang chạy: số URL `engine.control` bằng kích thước TP mà các plugin báo về, mọi host qua được lab guard, và mỗi injector có liệt kê loại lỗi trong `/v1/capabilities`.

## Ví dụ đầy đủ

Xem [`experiments/30-prefix-cache-poison.yaml`](../../experiments/30-prefix-cache-poison.yaml), tâm điểm của buổi demo, và [README của experiments](../../experiments/README.md) để có danh sách đầy đủ.
