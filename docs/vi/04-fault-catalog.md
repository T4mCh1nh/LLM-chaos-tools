[English](../04-fault-catalog.md) | **Tiếng Việt**

# 04 · Danh mục lỗi

Mỗi lỗi (fault) có một ID (`F-<LAYER>-nn`), một tên loại dùng trong spec (`layer.name`), một injector thực thi nó, và một độ ưu tiên. **Loud** (ồn ào) nghĩa là giám sát truyền thống (lỗi, độ trễ, health check) được kỳ vọng sẽ nhận ra. **Silent** (im lặng) nghĩa là không.

## Tổng quan

| ID | Loại | Injector | Mô phỏng | Kỳ vọng | Ưu tiên | Thẻ |
|---|---|---|---|---|---|---|
| F-API-01 | `api.latency` | proxy | gateway hoặc mạng chậm | loud | Must | LC-016 |
| F-API-02 | `api.error` | proxy | 5xx/429 từ upstream | loud | Must | LC-016 |
| F-API-03 | `api.stream_cut` | proxy | stream SSE bị ngắt hoặc treo giữa chừng | gần như loud | Should | LC-016 |
| F-API-04 | `api.request_mutation` | proxy | gateway cấu hình sai: sai tham số sampling, mất system prompt, sai tên model hoặc LoRA | **silent** | Should | LC-036 |
| F-INF-01 | `infra.process_kill` | node agent | engine crash hoặc bị OOM kill | loud | Must | LC-022 |
| F-INF-02 | `infra.process_pause` | node agent | engine treo (SIGSTOP) | loud | Should | LC-022 |
| F-INF-03 | `infra.network` | node agent (tc) | trễ, mất hoặc đảo thứ tự gói tin | loud | Should | LC-041 |
| F-INF-04 | `infra.pod_kill` | k8s actuator | pod bị evict hoặc mất node | loud | Should | LC-041 |
| F-GPU-01 | `gpu.compute_hog` | node agent | "hàng xóm ồn ào" trên GPU dùng chung | loud (độ trễ) | Must | LC-022 |
| F-GPU-02 | `gpu.memory_pressure` | node agent | tiến trình lạ chiếm VRAM | loud khi khởi động lại | Should | LC-022 |
| F-GPU-03 | `gpu.throttle` | node agent | hạ xung do nhiệt hoặc công suất | loud (độ trễ) | Should | LC-043 |
| F-MDL-01 | `model.weight_bitflip` | engine plugin | SDC hoặc lật bit trong bộ nhớ trọng số | **silent** | Must | LC-031 |
| F-MDL-02 | `model.kv_bitflip` | engine plugin | lỗi mềm trong KV cache của các request đang chạy | **silent** | Must | LC-032 |
| F-MDL-03 | `model.prefix_cache_corrupt` | engine plugin | các block prefix cache *dùng chung* bị hỏng | **silent, kéo dài, dùng chung** | Must | LC-033 |
| F-MDL-04 | `model.activation_noise` | engine plugin (eager) | đơn vị tính toán lỗi hoặc bug kernel | silent | Could | n/a |
| F-COM-01 | `comm.straggler` | engine plugin | rank hoặc đường truyền chậm trong TP | loud (độ trễ) | Should | LC-042 |
| F-COM-02 | `comm.allreduce_delay` | engine plugin (eager) | collective NCCL chậm | loud (độ trễ) | Should | LC-042 |
| F-COM-03 | `comm.allreduce_corrupt` | engine plugin (eager) | kết quả collective bị hỏng trên một rank | silent | Could | n/a |

## Bộ từ vựng tham số chung

| Tham số | Kiểu | Dùng bởi | Ý nghĩa |
|---|---|---|---|
| `probability` | float 0–1 | api, comm | xác suất một request hoặc một bước bị ảnh hưởng |
| `excludeCanary` / `targetRequests` | bool / enum | api, model | loại lưu lượng canary ra (`excludeCanary: true`) hoặc chỉ nhắm request canary hay không phải canary (`any`, `canary`, `non_canary`) |
| `bit` | enum hoặc int | model, comm | `sign`, `exponent_msb`, `exponent`, `mantissa`, `random`, hoặc một chỉ số bit tường minh |
| `layers` | list[int] hoặc `all` | model | chỉ số các decoder layer |
| `ranks` | list[int] hoặc `all` | model, comm | các rank TP |
| `mode` | `once` hoặc `periodic` | model | một lần, hoặc lặp lại mỗi `interval` |
| `ttl` | duration | tất cả (cấp trên cùng) | độ dài lease. Bị giới hạn bởi `max_ttl` của lỗi |

Các params model nằm trong `src/llm_chaos/faults/<layer>/params.py` (LC-011) và là tham chiếu chính xác: mọi trường đều viết camelCase trong YAML, và trường không xác định là lỗi. Thời lượng được viết `500ms`, `30s`, `5m`, `1h`.

**Bộ chọn API.** Mọi lỗi `api.*` đều nhận thêm `probability` (mặc định 1), `path` (glob trên path của request), `model` (trường `model` của body JSON), `headerMatch` (header → giá trị, tất cả phải khớp; tên không phân biệt hoa thường) và `excludeCanary` (mặc định false). Việc rút xác suất dùng bộ sinh có seed của lỗi và chỉ xảy ra với các request đã qua mọi bộ lọc khác, nên các request bị ảnh hưởng tái lập được với cùng seed và cùng thứ tự request. Khi nhiều lỗi cùng khớp một request, `api.error` trả lời trước; nếu không thì các độ trễ được cộng dồn.

**Giới hạn lease (`max_ttl`).** Mặc định 30 phút; 10 phút cho `infra.process_kill`, `infra.process_pause` và `infra.pod_kill`, vì một engine bị treo hoặc biến mất là trạng thái gây gián đoạn nhiều nhất nếu bị bỏ lại.

### Vị trí bit theo dtype

| dtype | sign | bit số mũ | bit định trị | `exponent_msb` |
|---|---|---|---|---|
| fp32 | 31 | 30–23 | 22–0 | 30 |
| fp16 | 15 | 14–10 | 9–0 | 14 |
| bf16 | 15 | 14–7 | 6–0 | 14 |
| fp8 e4m3 (KV cache, nếu bật) | 7 | 6–3 | 2–0 | 6 |

Lật `exponent_msb` thường tạo ra giá trị cực lớn hoặc cực nhỏ, hay dẫn tới NaN hoặc Inf ở phía sau, và gây hại nhiều nhất. Lật bit định trị thường bị che lấp. Sự tương phản đó là cốt lõi của nghiên cứu độ nhạy (RQ4).

## Thẻ lỗi

### F-API-01 · `api.latency`

- **Cơ chế:** proxy ngủ `delay ± jitter` (phân phối đều, không bao giờ dưới 0, rút từ bộ sinh có seed của lỗi) trước khi chuyển tiếp, hoặc giữa các sự kiện SSE khi đặt `where: between_chunks`. Với `between_chunks`, các response không phải stream SSE không bị làm chậm, và nội dung byte không đổi.
- **Tham số:** `delay`, `jitter`, `where` (`before_upstream`, `between_chunks`), cộng bộ chọn API.
- **Triệu chứng:** TTFT và độ trễ đầu-cuối tăng, nội dung vẫn đúng.
- **Phát hiện kỳ vọng:** cảnh báo SLO. Canary **không** được báo động về nội dung, nên lỗi này là nhóm đối chứng cho báo động giả.
- **Khôi phục:** ngừng làm chậm. Đảo ngược được.

### F-API-02 · `api.error`

- **Cơ chế:** proxy trả về `status` mà không gọi upstream, với xác suất `p`. Body mặc định là lỗi kiểu OpenAI (`{"error": {"message", "type", "code"}}`); `body` thay nó bằng văn bản thuần. `retryAfter` đặt `Retry-After` theo số giây nguyên, làm tròn lên.
- **Tham số:** `status` (429, 500, 502, 503 hoặc 504; mặc định 503), `body`, `retryAfter`, cộng bộ chọn API.
- **Phát hiện kỳ vọng:** cảnh báo tỉ lệ lỗi. Canary probe ghi `outcome=error` (không phải `fail`).

### F-API-03 · `api.stream_cut`

- **Cơ chế:** chuyển tiếp `afterChunks` sự kiện SSE (sự kiện `data:` hoàn chỉnh, không phải lần đọc TCP), rồi kết thúc response khi chưa xong, để client thấy một stream bị cắt cụt (`cut`), hoặc trước đó giữ kết nối mở mà không gửi gì, cho tới khi lỗi được khôi phục hoặc client bỏ đi (`stall`). Chỉ response SSE bị ảnh hưởng; proxy yêu cầu upstream gửi stream không nén trong khi lỗi khớp một request.
- **Tham số:** `afterChunks` (mặc định 1), `mode` (cut, stall), cộng bộ chọn API.
- **Triệu chứng:** câu trả lời bị cắt cụt. Client có thể coi chúng là hoàn chỉnh, nên lỗi này im lặng *một phần*.

### F-API-04 · `api.request_mutation`

- **Cơ chế:** proxy viết lại request: ghi đè `temperature`, bỏ hoặc cắt ngắn system prompt, đổi `model`, kẹp `max_tokens`.
- **Tham số:** `set` (trường → giá trị, ví dụ `temperature`, `model`, `max_tokens`), `dropSystemPrompt`, `truncateSystemPrompt` (số ký tự của system message được giữ lại), cộng bộ chọn API. Cần ít nhất một phép biến đổi; `dropSystemPrompt` và `truncateSystemPrompt` loại trừ nhau.
- **Vì sao quan trọng:** đây là lỗi im lặng phổ biến nhất trong các triển khai thực tế (cấu hình bị trôi) và dễ tái hiện.
- **Phát hiện kỳ vọng:** golden probe đi qua proxy. Đo trường hợp canary đi vòng qua gateway (`via: engine`) như một đối chứng âm.

### F-INF-01 · `infra.process_kill`

- **Cơ chế:** SIGKILL (hoặc SIGTERM) tới tiến trình hoặc container của engine.
- **Tham số:** `target` (đúng một trong `pid`, `container`, `match`; PID 1 bị từ chối), `signal` (mặc định `SIGKILL`, hoặc `SIGTERM`).
- **Phát hiện kỳ vọng:** health check và lỗi. Đo thời gian phục hồi, tính cả việc nạp lại mô hình.
- **An toàn:** về bản chất không đảo ngược được, nên khôi phục nghĩa là chờ bộ giám sát (restart policy của compose hoặc k8s) khởi động lại engine. `verify` phải đủ dài.

### F-INF-02 · `infra.process_pause`

- **Cơ chế:** SIGSTOP, rồi SIGCONT khi khôi phục.
- **Triệu chứng:** treo hoàn toàn. Request bị timeout ở proxy.
- **An toàn:** lease đảm bảo có SIGCONT, và state file ghi lại các PID đang bị pause.

### F-INF-03 · `infra.network`

- **Cơ chế:** `tc qdisc add dev <iface> root netem delay … loss …` bên trong network namespace của mục tiêu.
- **Tham số:** `target`, `interface` (mặc định `eth0`), `delay`, `jitter`, `loss`, `reorder`, `direction` (egress). Ít nhất một trong `delay`, `loss`, `reorder`; `jitter` và `reorder` cần có `delay`.
- **An toàn:** qdisc ban đầu được lưu vào state file và được khôi phục khi recover, kể cả sau khi agent khởi động lại.

### F-INF-04 · `infra.pod_kill`

- **Cơ chế:** xóa các pod khớp `targets.k8s.selector` trong một namespace được phép.
- **Tham số:** `count` (mặc định 1), `gracePeriod`, `force`.
- **Phát hiện kỳ vọng:** cảnh báo readiness hoặc availability.

### F-GPU-01 · `gpu.compute_hog`

- **Cơ chế:** một subprocess chạy vòng lặp nhân ma trận trên GPU mục tiêu với tỉ lệ hoạt động `utilization`.
- **Tham số:** `gpu` (mặc định 0), `utilization` (0–1, mặc định 1), `matrixSize` (mặc định 4096).
- **Triệu chứng:** throughput giảm và độ trễ tăng. Nội dung vẫn đúng.

### F-GPU-02 · `gpu.memory_pressure`

- **Cơ chế:** cấp phát `bytes` hoặc `fraction` VRAM còn trống trong một tiến trình riêng.
- **Tham số:** `gpu`, và đúng một trong `bytes`, `fraction`.
- **Ghi chú:** vLLM cấp phát trước vùng KV lúc khởi động, nên tác động chủ yếu thấy khi engine khởi động lại hoặc scale up (OOM). Hãy ghi lại hành vi quan sát được. Đó là một phát hiện hợp lệ.

### F-GPU-03 · `gpu.throttle`

- **Cơ chế:** `nvidia-smi -lgc <min,max>` để khóa xung, hoặc `-pl <watts>` để đặt giới hạn công suất. Khôi phục dùng `-rgc` và giới hạn công suất ban đầu.
- **Tham số:** `gpu`, `clocks` (`{min, max}` theo MHz), `powerLimitWatts`; ít nhất một trong hai tham số sau.
- **Yêu cầu:** root trên máy vật lý, và GPU cùng driver hỗ trợ. LC-007 kiểm tra điều này.
- **An toàn:** lưu xung và giới hạn công suất ban đầu trước khi đổi, và khôi phục khi recover hoặc khi agent khởi động.

### F-MDL-01 · `model.weight_bitflip`

- **Cơ chế:** tại một điểm an toàn, chọn `elements` chỉ số trong `parameter` (tên chính xác hoặc glob) bằng RNG có seed và XOR bit `bit`. Lưu các bit gốc vào undo log.
- **Tham số:** `parameter` (tên chính xác hoặc glob), `elements` (mặc định 1), `bit` (mặc định `exponent_msb`), `ranks` (mặc định `all`).
- **Triệu chứng:** tùy vị trí và bit: trôi nhẹ, sai sự thật hoặc sai số học, đổi ngôn ngữ, lặp lại, rác.
- **Độ kéo dài:** cho tới khi khôi phục. Khôi phục trả lại các bit chính xác, và một test kiểm tra checksum trước và sau.
- **Phát hiện kỳ vọng:** C-02 logprob fingerprint (rất nhạy) và C-01 golden.
- **Ghi chú:** với TP, mỗi rank giữ một shard, nên `ranks` chọn shard nào. Trọng số đã lượng tử hóa nằm ngoài phạm vi v1, và executor từ chối chúng.

### F-MDL-02 · `model.kv_bitflip`

- **Cơ chế:** tại một điểm an toàn, chọn `blocks.count` block thuộc các request đang chạy (lọc theo `targetRequests`), rồi lật `elementsPerBlock` phần tử trong K, V hoặc cả hai của `layers`.
- **Tham số:** `layers`, `tensor` (k, v, both), `blocks` (đúng một trong `count`, `ids`), `elementsPerBlock`, `bit`, `targetRequests`, `mode`, `interval` (bắt buộc với `periodic`, bị từ chối với `once`).
- **Độ kéo dài:** tạm thời. Chỉ ảnh hưởng các request sở hữu block đó, cho tới khi chúng xong. (Một block sau đó trở thành prefix block được cache thì thuộc F-MDL-03.)
- **Điểm nghiên cứu chính:** canary chỉ thấy lỗi này nếu một request canary sở hữu block bị hỏng. Xác suất phát hiện tỉ lệ với phần KV block mà canary chiếm. RQ2 đo điều này với `targetRequests: any` so với `canary`.
- **Câu hỏi mở cho LC-005:** làm sao ánh xạ request sang block bên trong worker tại một điểm an toàn.

### F-MDL-03 · `model.prefix_cache_corrupt`

- **Cơ chế:**
  1. Plugin theo dõi một request có các token prompt bắt đầu bằng `prefixFile` đã tokenize (hoặc `prefixTokens`).
  2. Khi prefill của request đó hoàn tất, plugin làm hỏng `blocks.first` block đầy đủ đầu tiên của prefix (tất cả hoặc các `layers` được chọn).
  3. Các block bị hỏng nằm lại trong prefix cache, và mọi request sau có cùng prefix đều dùng lại chúng.
- **Tham số:** đúng một trong `prefixFile`, `prefixTokens`; `blocks` (`first: n`, mặc định 1), `elementsPerBlock`, `bit`, `layers`, `plant` (`next_request` hoặc `send_seed_request`).
- **Triệu chứng:** *mọi* cuộc hội thoại dùng system prompt đó đều xuống cấp. HTTP 200, độ trễ bình thường, metric GPU bình thường.
- **Khôi phục:** giải phóng lỗi, rồi `POST /reset_prefix_cache` (cần `VLLM_SERVER_DEV_MODE=1`, chỉ trong lab). Thử lại cho tới khi engine rảnh nếu lệnh reset bị từ chối.
- **Phát hiện kỳ vọng:** C-03 prefix differential: cùng một prompt với cache hit dùng chung so với một lần tính mới bị ép bằng `cache_salt`. Khác biệt nghĩa là cache đã hỏng.
- **Tâm điểm của buổi demo.**

### F-MDL-04 · `model.activation_noise` (Could)

- **Cơ chế:** một forward hook thêm nhiễu hoặc lật bit trong activation của các module được chọn. Cần `--enforce-eager`.
- **Tham số:** `modules` (glob), `kind` (`gaussian` hoặc `bitflip`), `std`, `bit`, `probability`.

### F-COM-01 · `comm.straggler`

- **Cơ chế:** (các) rank `ranks` ngủ `delay` trước mỗi bước với xác suất `probability`. Các rank khác chờ ở collective kế tiếp.
- **Chạy được với CUDA graph:** có, vì độ trễ xảy ra ở ranh giới bước.
- **Phát hiện kỳ vọng:** SLO độ trễ. Nội dung vẫn đúng, nên lỗi này cũng là đối chứng báo động giả cho canary.

### F-COM-02 · `comm.allreduce_delay`

- **Cơ chế:** bọc hàm all-reduce của TP và làm chậm nó trên các rank được chọn. Cần `--enforce-eager`.
- **Tham số:** `ranks`, `delay`, `probability`.

### F-COM-03 · `comm.allreduce_corrupt` (Could)

- **Cơ chế:** lật bit trong output all-reduce trên một rank, khiến các rank lệch nhau. Cần `--enforce-eager`.
- **Tham số:** `ranks`, `elements`, `bit`, `probability`.

## Thêm một lỗi

1. Chạy `/new-fault layer.name` (Claude Code) hoặc làm theo prompt P-05 trong [prompt library](../vibe/prompt-library.md).
2. Thêm một hàng vào bảng tổng quan và một thẻ ở đây (trang tiếng Anh, rồi cập nhật bản dịch này).
3. Thêm một ví dụ trong `experiments/`.
4. Viết test: kiểm tra params (unit), hành vi executor (unit với mảng CPU khi có thể, nếu không thì GPU), khôi phục idempotent.
