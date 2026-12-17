[English](../05-canary-detection.md) | **Tiếng Việt**

# 05 · Canary & phát hiện lỗi im lặng

## Mục tiêu

Giám sát truyền thống trả lời câu hỏi "nó có đang chạy và có nhanh không?". Canary (các yêu cầu thăm dò có đáp án biết trước, gửi đều đặn vào hệ thống thật) trả lời câu hỏi **"nó có còn đúng không?"**. Canary làm việc đó liên tục, với chi phí thấp, theo cách có thể đặt cảnh báo và quy về một replica hoặc một cache cụ thể.

## Một lỗi im lặng trông như thế nào

| Tín hiệu | Khi có lỗi im lặng |
|---|---|
| Mã trạng thái HTTP | 200 |
| Độ trễ (TTFT, TPOT, e2e) | bình thường |
| Mức dùng GPU, bộ nhớ, nhiệt độ | bình thường |
| Hàng đợi vLLM, mức dùng KV | bình thường |
| **Output** | trôi chảy nhưng sai: sai số học, sai sự thật, đổi ngôn ngữ, lặp lại, JSON sai định dạng, logprob trôi nhẹ |

Vì vậy kết luận của canary chỉ dựa trên **nội dung** (quy tắc 5 trong AGENTS.md).

## Các loại probe

| ID | Loại | Cách hoạt động | Phát hiện tốt nhất | Điểm mù | Chi phí mỗi probe |
|---|---|---|---|---|---|
| C-01 | `golden_exact` | Prompt ngắn có đáp án kiểm chứng được (số học, sắp xếp, sự thật, JSON) ở temperature 0. So sánh bằng khớp chính xác, regex, số hoặc JSON | hỏng nặng, cấu hình bị trôi (F-API-04) | trôi nhẹ không làm đổi đáp án | ~20–50 token |
| C-02 | `logprob_fingerprint` | Gửi một đoạn văn cố định với `prompt_logprobs` và `max_tokens=1` (chỉ prefill). So logprob từng token với một baseline đã hiệu chỉnh (trung bình và giá trị lớn nhất của sai lệch tuyệt đối) | hỏng trọng số, mọi kiểu trôi số liệu kéo dài | lỗi tạm thời theo từng request | ~100–200 token prompt, không decode |
| C-03 | `prefix_differential` | Với mỗi prefix nóng: request A không có salt (dùng prefix cache chung) và request B với `cache_salt` ngẫu nhiên (ép tính mới). So sánh output hoặc logprob của A và B | hỏng prefix cache (F-MDL-03) | lỗi tác động lên cả hai đường như nhau (vd. trọng số) | 2 × (prefix + ~24 token) |
| C-04 | `cross_replica` | Gửi cùng một probe tới các replica R1..Rn (n ≥ 2, lý tưởng là 3) và so sánh. Bỏ phiếu đa số khoanh vùng replica lỗi | lỗi cục bộ ở một replica (một GPU hỏng) | lỗi tác động lên mọi replica | n × probe |
| C-05 | `echo_checksum` | "Repeat exactly: `<random 24-char nonce>`". Output kỳ vọng = nonce. Không cần baseline | hỏng nặng, bug tokenizer hoặc sampling | trôi nhẹ | ~40 token |

## Định dạng golden set

Mỗi dòng trong `canary-sets/*.jsonl` là một object JSON. Các trường theo loại:

| Trường | Loại | Ý nghĩa |
|---|---|---|
| `id` | tất cả | duy nhất, ổn định |
| `kind` | tất cả | `golden_exact`, `logprob_fingerprint`, `prefix_differential`, `cross_replica`, `echo_checksum` |
| `messages` hoặc `prompt` | C-01, C-03, C-04 | các chat message hoặc một prompt completion thô |
| `expected` | C-01, C-04 | một chuỗi, hoặc một object khi `match: json` |
| `match` | C-01, C-04, C-05 | `exact`, `exact_stripped`, `regex`, `numeric`, `json` |
| `text` | C-02 | đoạn văn để chấm điểm (thuộc phạm vi công cộng hoặc tự viết) |
| `baseline` | C-02, C-03 | do builder điền: logprob của token, thống kê dung sai |
| `prefixRef` | C-03 | đường dẫn tới file prefix nóng |
| `compare` | C-03 | `text` hoặc `logprobs` |
| `template`, `nonceLength`, `nonceAlphabet` | C-05 | cách sinh nonce |
| `maxTokens` | tất cả | giới hạn số token sinh ra |
| `minMargin` | C-01 | do builder điền: khoảng cách logprob nhỏ nhất giữa top-1 và top-2 trên mọi token sinh ra |
| `tags` | tất cả | tự do |

File đi kèm `<set>.meta.json` chứa `{model, engine, engineVersion, dtype, kvCacheDtype, tp, createdAt, calibration: {runs, loadLevels, perProbeStats}}`. Một bộ probe từ chối chạy trên một mục tiêu không khớp (FR-39).

<a id="the-golden-set-builder-high-margin-selection"></a>

## Bộ dựng golden set (chọn probe biên độ cao)

Suy luận không bất biến theo batch: dưới các mức tải khác nhau, cùng một prompt ở temperature 0 có thể cho ra token khác khi hai ứng viên gần như ngang nhau. Vì vậy builder chỉ giữ những probe có đáp án **cách xa mọi thế hòa**.

```mermaid
flowchart TB
  GEN["Sinh ứng viên<br/>(template × seed)"] --> RUN["Chạy mỗi ứng viên K lần<br/>ở 3+ mức tải, logprobs=2"]
  RUN --> STABLE{"Output giống nhau<br/>mọi lần?"}
  STABLE -- không --> DROP["loại bỏ"]
  STABLE -- có --> MARGIN{"biên top1-top2 nhỏ nhất<br/>≥ ngưỡng?"}
  MARGIN -- không --> DROP
  MARGIN -- có --> KEEP["giữ lại + lưu minMargin,<br/>thống kê baseline"]
  KEEP --> META["ghi set + meta.json"]
```

Hiệu chỉnh cho C-02 và C-03: chạy mỗi probe N ≥ 30 lần qua các mức tải (rảnh, trung bình, cao) và lưu trung bình cùng độ lệch chuẩn của sai lệch tuyệt đối từng token. Ngưỡng cảnh báo mặc định là `mean + k·std`, với `k` được chọn trên các lần chạy kiểm chứng để đạt mục tiêu báo động giả.

Spike **[LC-006](../spikes/LC-006-nondeterminism.md)** đo mức độ không tất định thực tế trên phần cứng của chúng tôi trước khi cố định các giá trị mặc định này. Phiên bản vLLM được ghim có chế độ bất biến theo batch (`VLLM_BATCH_INVARIANT=1`); spike đo chi phí của nó và xem nó có loại bỏ được sự dao động hay không.

## Tín hiệu và bộ phát hiện

| Tín hiệu | Tính từ | Khoảng giá trị |
|---|---|---|
| `pass_ratio` | kết quả C-01, C-04, C-05 trên một cửa sổ trượt | 0–1 |
| `logprob_drift` | C-02: khoảng cách chuẩn hóa tới baseline, `(d − mean) / std` | ≥ 0 (giống z-score) |
| `prefix_divergence` | C-03: tỉ lệ probe prefix nóng có A ≠ B vượt dung sai | 0–1 |
| `replica_disagreement` | C-04: tỉ lệ probe mà một replica không đồng ý với đa số | 0–1 cho mỗi replica |

| Bộ phát hiện | Dùng cho | Tham số |
|---|---|---|
| `threshold` | ngưỡng đơn giản | `above` hoặc `below`, `for` |
| `ewma` | làm mượt các tỉ lệ nhiễu | `alpha`, `above` hoặc `below` |
| `cusum` | dịch chuyển nhỏ nhưng kéo dài (trôi trọng số) | `k` (độ chùng), `h` (ngưỡng quyết định) |

Một cảnh báo đặt `llmchaos_canary_alert{detector,target}=1`, phát ra một sự kiện `AlertFired`, và (ở chế độ service) được luật cảnh báo Prometheus `LLMCanaryContentFailure` bắt lấy.

## Lập lịch và chi phí

- Mỗi bộ probe có một `interval`. Bộ lập lịch thêm jitter ±20 % để không đồng bộ với ranh giới batch.
- Mỗi nhịp chạy **một** bản ghi của bộ: bản ghi kế tiếp trong một chu kỳ đã xáo trộn theo seed. Như vậy một bộ tốn một probe mỗi interval dù lớn cỡ nào, và mỗi bản ghi chạy một lần mỗi chu kỳ.
- Một ngân sách token (`maxTokensPerMinute`) giới hạn chi phí trong một phút trượt. Một probe sẽ vượt ngân sách thì bị **bỏ qua** (được đếm trong trạng thái), không bị tính là fail. Chi phí được đo trong RQ3 ở nhiều tần suất.
- `pass_ratio` được tính trên một cửa sổ trượt (mặc định 60 s) chỉ từ các kết luận `pass` và `fail`. Một `error` (không có câu trả lời dùng được: lỗi truyền tải, mã trạng thái khác 200) không phải kết luận về nội dung và bị loại ra.
- Request canary mang header `X-LLMChaos-Canary: 1`. Proxy có thể đếm chúng riêng, và lỗi có thể bao gồm hoặc loại trừ chúng.
- `priority` của request trong vLLM có thể hạ ưu tiên canary **chỉ** khi engine chạy với priority scheduling. Việc này là tùy chọn và được ghi lại trong spike.

## Giới hạn đã biết (nêu rõ trong báo cáo)

1. **Hỏng tạm thời theo từng request** (F-MDL-02 trên các request ngẫu nhiên) chỉ được phát hiện khi nó rơi vào một request canary. Với tỉ lệ canary là *s* trong số KV block đang dùng, xác suất phát hiện mỗi sự kiện vào khoảng *s*. Đây là giới hạn cơ bản của phát hiện dựa trên lấy mẫu và là một kết quả RQ2 được dự đoán trước.
2. **Fingerprint phụ thuộc vào mô hình và engine.** Mỗi lần đổi mô hình, engine hoặc dtype đều cần hiệu chỉnh lại (FR-39 bắt buộc điều này).
3. **Prefix differential cần biết các prefix nóng**: từ cấu hình, hoặc sau này từ việc khai thác log của gateway.
4. **Canary tranh giành tài nguyên.** Giữ tần suất trong ngân sách và đo nó.
