[English](../02-requirements.md) | **Tiếng Việt**

# 02 · Yêu cầu

Độ ưu tiên dùng MoSCoW: **M**ust (bắt buộc), **S**hould (nên có), **C**ould (có thể có), **W**on't (không làm trong phiên bản này). Các cột milestone tham chiếu tới [08-roadmap.md](../08-roadmap.md).

## Tác nhân

| Tác nhân | Mô tả |
|---|---|
| **SRE / kỹ sư nền tảng ML** (chính) | Chạy thí nghiệm trên một hệ thống phục vụ ở lab hoặc staging và vận hành dịch vụ canary |
| **Nhà nghiên cứu** | Chạy các chiến dịch đánh giá và phân tích chất lượng phát hiện |
| **Pipeline CI** | Chạy thí nghiệm tự động, ví dụ trước khi nâng cấp vLLM hoặc mô hình |
| **Quản trị lab** | Sở hữu các máy GPU và cấp đặc quyền cho node agent |

## Use case

| ID | Use case | Tác nhân | Luồng chính (tóm tắt) |
|---|---|---|---|
| UC-01 | Chạy một thí nghiệm | SRE | viết hoặc chọn YAML → `llmchaos validate` → `llmchaos run` → đọc báo cáo |
| UC-02 | Gây một lỗi tức thời | SRE | `llmchaos inject <type> --ttl 60s ...` → quan sát trên Grafana → `llmchaos recover` |
| UC-03 | Dừng khẩn cấp | SRE | `llmchaos panic` → mọi injector khôi phục mọi lỗi |
| UC-04 | Vận hành canary liên tục | SRE | `llmchaos canary serve` → Prometheus scrape → luật cảnh báo |
| UC-05 | Dựng và hiệu chỉnh golden set | SRE / Nhà nghiên cứu | `llmchaos canary build-golden` trên một engine không lỗi với nhiều mức tải khác nhau |
| UC-06 | Theo dõi hệ thống | SRE | Grafana: "Classic health" so với "Canary truth" + chú thích (annotation) lỗi |
| UC-07 | Chạy một chiến dịch đánh giá | Nhà nghiên cứu | YAML chiến dịch → N lần chạy × các seed → bảng tổng hợp và hình |
| UC-08 | Thêm một lỗi hoặc probe tùy biến | Developer | cài đặt interface Fault/Probe → đăng ký qua entry point → kiểm thử |
| UC-09 | Chặn việc nâng cấp engine trong CI | CI | chạy bộ smoke + lỗi im lặng trên image ứng viên → báo lỗi nếu bỏ sót phát hiện |

## Yêu cầu chức năng

### Spec thí nghiệm & điều phối

| ID | Yêu cầu | Ưu tiên | Milestone |
|---|---|---|---|
| FR-01 | Nạp và kiểm tra YAML thí nghiệm (`llmchaos.dev/v1alpha1`) với lỗi ở mức từng trường, và xuất JSON Schema | M | M1 |
| FR-02 | Thực hiện các pha PRECHECK → STEADY_STATE → INJECT/OBSERVE → RECOVER → VERIFY → REPORT | M | M1 |
| FR-03 | Đánh giá điều kiện hủy (PromQL hoặc tín hiệu canary, với thời lượng `for:`). Khi hủy, RECOVER vẫn chạy | M | M1 |
| FR-04 | `--dry-run`: phân giải và kiểm tra mọi thứ, liên hệ injector ở chế độ chỉ đọc, không gây lỗi | S | M1 |
| FR-05 | Nhiều lỗi trong một thí nghiệm theo một dòng thời gian. Chiến dịch với số lần lặp và quét seed | S | M3 |
| FR-06 | CLI tức thời `inject`, `recover`, `panic`, `faults list` | M | M1 |
| FR-07 | Ghi một thư mục run đầy đủ (spec đã phân giải, sự kiện, kết quả canary, ảnh chụp metric, tóm tắt) | M | M1 |

### Lỗi (fault)

| ID | Yêu cầu | Ưu tiên | Milestone |
|---|---|---|---|
| FR-10 | Lỗi API: độ trễ và lỗi trả về (M); cắt stream (S); sửa request im lặng (S) | M/S | M1/M2 |
| FR-11 | Lỗi hạ tầng: kill tiến trình (M); pause tiến trình (S); trễ/mất gói mạng (S); kill pod (S) | M/S | M1/M3 |
| FR-12 | Lỗi GPU: chiếm dụng tính toán (M); áp lực bộ nhớ (S); giới hạn xung/công suất (S) | M/S | M1/M3 |
| FR-13 | Lỗi trạng thái mô hình bên trong vLLM: lật bit trọng số, lật bit KV cache, làm hỏng prefix cache (M); nhiễu activation (C) | M/C | M2 |
| FR-14 | Lỗi truyền thông với TP=2: rank chậm (straggler), trễ all-reduce (S); làm hỏng all-reduce (C) | S/C | M3 |
| FR-15 | Chọn bit theo dtype: bit dấu, MSB của số mũ, số mũ, phần định trị, ngẫu nhiên, chỉ số tường minh | M | M2 |
| FR-16 | Bộ chọn cho lỗi mô hình: layer, K/V, số lượng hoặc id block, số phần tử, rank, request mục tiêu (bất kỳ, canary, không phải canary) | M | M2 |
| FR-17 | Registry lỗi có cơ chế khám phá qua Python entry point (lỗi của bên thứ ba) | S | M1 |

### An toàn

| ID | Yêu cầu | Ưu tiên | Milestone |
|---|---|---|---|
| FR-20 | Lab guard: injector từ chối trừ khi lab mode đang bật và mục tiêu nằm trong allow-list (k8s: cả nhãn namespace) | M | M1 |
| FR-21 | Mỗi lỗi có một TTL lease với heartbeat. Injector tự khôi phục khi lease hết hạn (dead-man switch: cơ chế tự ngắt khi mất tín hiệu từ người điều khiển) | M | M1 |
| FR-22 | Khôi phục idempotent (gọi nhiều lần cho cùng kết quả). Lỗi đảo ngược được phải khôi phục trạng thái gốc chính xác từng bit từ undo log | M | M1/M2 |
| FR-23 | Panic: khôi phục mọi lỗi trên mọi injector đã biết | M | M1 |
| FR-24 | Audit log chỉ-ghi-thêm cho mọi lần inject và recover (ai, cái gì, tham số, seed, kết quả) | M | M1 |
| FR-25 | Các thay đổi trạng thái máy (xung, công suất, tc) được lưu xuống trước khi áp dụng, để việc khôi phục vẫn đúng sau khi crash | S | M3 |

### Canary & phát hiện

| ID | Yêu cầu | Ưu tiên | Milestone |
|---|---|---|---|
| FR-30 | Probe C-01 `golden_exact` với so khớp chính xác, regex, số và JSON | M | M1 |
| FR-31 | Probe C-02 `logprob_fingerprint` dùng prompt logprob, so với một baseline đã hiệu chỉnh | M | M1 |
| FR-32 | Probe C-03 `prefix_differential`: cache hit so với cache miss bị ép bằng `cache_salt` trên các prefix nóng | M | M2 |
| FR-33 | Probe C-05 `echo_checksum` không cần baseline | S | M1 |
| FR-34 | Probe C-04 `cross_replica` so sánh các replica và khoanh vùng replica lỗi | S | M3 |
| FR-35 | Bộ dựng golden set: sinh ứng viên, chọn probe biên độ cao, hiệu chỉnh dưới tải, file meta đi kèm | M | M1 |
| FR-36 | Bộ phát hiện: ngưỡng (M), EWMA (M), CUSUM (S), với debounce `for:` | M/S | M2 |
| FR-37 | Dịch vụ canary chạy lâu dài với `/metrics` và `/v1/canary/status` | M | M1 |
| FR-38 | Bộ lập lịch với chu kỳ, độ lệch ngẫu nhiên (jitter) và ngân sách token riêng cho từng bộ probe | S | M2 |
| FR-39 | Từ chối chạy một bộ probe có meta (mô hình, phiên bản engine, dtype) không khớp với mục tiêu | S | M2 |

### Observability, tải, báo cáo

| ID | Yêu cầu | Ưu tiên | Milestone |
|---|---|---|---|
| FR-40 | Metric Prometheus như liệt kê trong [03-architecture.md](03-architecture.md#metrics) | M | M1 |
| FR-41 | Dashboard Grafana với các hàng "Classic health" và "Canary truth" tách riêng | M | M1 |
| FR-42 | Annotation Grafana cho các sự kiện inject, recover và cảnh báo | S | M2 |
| FR-43 | Báo cáo HTML + JSON với dòng thời gian, bảng phát hiện và kết luận (`SILENT_DETECTED`, …) | M | M3 |
| FR-50 | Bộ sinh tải: mẫu hằng số, Poisson và bùng nổ (burst); bộ dữ liệu có sẵn; streaming; có seed | M | M1 |
| FR-51 | Ghi lại output tham chiếu khi không có lỗi, để đo độ lệch trong lúc có lỗi | S | M2 |

### Nền tảng & đánh giá

| ID | Yêu cầu | Ưu tiên | Milestone |
|---|---|---|---|
| FR-60 | Lab stack bằng Docker Compose (vLLM + Prometheus + Grafana + DCGM exporter) | M | M0 |
| FR-61 | Image engine có cài plugin; image cho các injector | M | M2 |
| FR-62 | Triển khai k3s (kustomize) với node agent chạy dạng DaemonSet | S | M3 |
| FR-63 | Hành động k8s: kill pod, chaos mạng trong namespace của pod | S | M3 |
| FR-70 | Bộ chạy chiến dịch + đo thiệt hại (độ giảm độ chính xác tác vụ / độ lệch output) | M | M4 |
| FR-71 | Công cụ nghiên cứu độ nhạy (vị trí bit × layer × tensor) | C | M4 |
| FR-80 | Giao diện web tùy biến | W | n/a |
| FR-81 | Engine khác ngoài vLLM | W | n/a |

## Yêu cầu phi chức năng

| ID | Hạng mục | Yêu cầu |
|---|---|---|
| NFR-01 | An toàn | Sau khi mất bộ điều khiển, mọi lỗi được khôi phục trong vòng TTL + 10 s. Sau `panic`, không lỗi nào còn hoạt động (có test). |
| NFR-02 | Tái lập | Cùng spec + seed + trạng thái engine cho ra cùng mục tiêu lỗi (block, phần tử, bit). Seed luôn được ghi lại. |
| NFR-03 | Chi phí | Khi không có lỗi nào hoạt động: proxy thêm ≤ 2 ms p50 / ≤ 5 ms p99 độ trễ; engine plugin làm giảm ≤ 1 % throughput. Canary ở tần suất mặc định tốn ≤ 5 % throughput. |
| NFR-04 | Chất lượng phát hiện | Các mục tiêu trong charter (O2) được đánh giá và báo cáo trung thực, kể cả những lần bỏ sót. |
| NFR-05 | Tính di động | Control plane là Python thuần và chạy trên Linux, macOS và Windows. Injector chạy trên Linux + NVIDIA. Kiểm chứng trên một GPU 24 GB. |
| NFR-06 | Tính dễ dùng | Quickstart ≤ 15 phút (không tính thời gian tải mô hình). Mọi lỗi CLI đều nêu nguyên nhân và cách sửa. |
| NFR-07 | Khả năng bảo trì | ruff sạch, mypy strict (trừ `integrations/`), unit coverage ≥ 70 % cho các package thuần, README của module luôn cập nhật. |
| NFR-08 | Tương thích | Đúng một phiên bản vLLM được ghim cho mỗi bản phát hành, với quy trình nâng cấp có tài liệu (chạy lại kiểm tra spike + test GPU). |
| NFR-09 | Bảo mật | FCP yêu cầu bearer token và chỉ bind vào 127.0.0.1 trừ khi được cấu hình khác. Không có bí mật trong log hay báo cáo. |
| NFR-10 | Tài liệu | MD là nguồn sự thật, HTML được sinh ra, và CI báo lỗi khi hai bên lệch nhau. Mọi thay đổi hợp đồng đều cập nhật tài liệu tương ứng. |

## Ràng buộc

- Lịch 14 tuần, một developer, ngân sách GPU hạn chế.
- Nội bộ vLLM thay đổi giữa các phiên bản, nên phần tích hợp được cô lập trong `integrations/vllm` và ghim phiên bản.
- Điều khiển xung và công suất GPU cần quyền root trên máy vật lý, điều mà GPU thuê dạng container thường không cho phép.
- Mô hình: ưu tiên mô hình có giấy phép dễ dãi (ví dụ Qwen2.5 Instruct, Apache-2.0) để demo và dữ liệu công bố không có rủi ro giấy phép.

## Truy vết (tóm tắt)

| Nhóm yêu cầu | Package | Thẻ |
|---|---|---|
| FR-01..07 | `spec`, `orchestrator`, `cli` | LC-010, LC-014, LC-015, LC-044 |
| FR-10..17 | `faults/*`, `proxy`, `node_agent`, `integrations/vllm`, `k8s` | LC-011, LC-016, LC-022, LC-030..036, LC-041..043 |
| FR-20..25 | `safety`, `control` | LC-012, LC-013 |
| FR-30..39 | `canary` | LC-018..020, LC-034, LC-035, LC-046 |
| FR-40..51 | `observability`, `loadgen`, `report` | LC-017, LC-021, LC-045 |
| FR-60..71 | `deploy`, `benchmarks` | LC-004, LC-040, LC-050..052 |
