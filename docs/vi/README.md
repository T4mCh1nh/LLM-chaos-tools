[English](../README.md) | **Tiếng Việt**

# Tài liệu LLM-Chaos

> Chaos engineering cho hệ thống phục vụ LLM. LLM-Chaos đưa các lỗi phần cứng và phần mềm sát thực tế vào một hệ thống suy luận (vLLM) và kiểm tra xem hệ thống giám sát của bạn có nhận ra không. Các canary probe (yêu cầu thăm dò có đáp án biết trước) bắt được những lỗi *im lặng* mà dashboard bỏ sót.

**Trạng thái:** chưa triển khai (đặc tả + cấu trúc) · **Phiên bản tài liệu:** 0.1 · **Cập nhật lần cuối:** 2026-12-14

Các file Markdown trong `docs/` là **nguồn sự thật**. Site HTML trong `docs/site/` được sinh bằng `make docs` (hoặc `uv run scripts/build_docs.py`). Không bao giờ sửa tay file HTML.

Tài liệu tham khảo nằm trong một bibliography duy nhất, [`references.bib`](../references.bib), và tài liệu trích dẫn chúng theo khóa, ví dụ `[basiri2016chaos]` (quy tắc trong [01](01-background-related-work.md)). `make docs-check` cũng kiểm tra rằng các trích dẫn và bibliography khớp nhau.

## Thứ tự đọc

| # | Tài liệu | Trả lời câu hỏi | Nên đọc nếu bạn là |
|---|---|---|---|
| 00 | [Project charter](../00-project-charter.md) (EN) | Vì sao, làm gì, ai làm, tiêu chí thành công | mọi người, đọc đầu tiên |
| 01 | [Bối cảnh & nghiên cứu liên quan](01-background-related-work.md) | Đã có gì, khoảng trống ở đâu | người phản biện, người viết báo cáo |
| 02 | [Yêu cầu](02-requirements.md) | FR/NFR, use case, MoSCoW | mọi người |
| 03 | [Kiến trúc](03-architecture.md) | Thành phần, giao thức FCP, phân tầng, metric | mọi developer |
| 04 | [Danh mục lỗi](04-fault-catalog.md) | Từng lỗi: cơ chế, tham số, triệu chứng, an toàn | R2, R4 |
| 05 | [Canary & phát hiện](05-canary-detection.md) | Cách phát hiện lỗi im lặng | R3 |
| 06 | [Đặc tả thí nghiệm](06-experiment-spec.md) | Tham chiếu schema YAML | R1, mọi người viết thí nghiệm |
| 07 | [Kế hoạch đánh giá](../07-evaluation-plan.md) (EN) | Câu hỏi nghiên cứu, metric, chiến dịch đo | R5, người viết báo cáo |
| 08 | [Roadmap](../08-roadmap.md) (EN) | Milestone, sprint, mốc kiểm tra | mọi người |
| 09 | [Backlog](09-backlog.md) | Thẻ công việc `LC-xxx` (đầu vào cho vibe coding) | mọi người, hằng ngày |
| 10 | [Môi trường phát triển](../10-dev-environment.md) (EN) | Phần cứng, cài đặt, cổng, biến môi trường | mọi người, tuần 1 |
| 11 | [Kịch bản demo](../11-demo-script.md) (EN) | Buổi demo bảo vệ, từng phút | mọi người, trước các buổi review |
| 12 | [Rủi ro & quyết định mở](../12-risks.md) (EN) | Sổ rủi ro, các quyết định còn chờ | R1, người hướng dẫn |
| 13 | [Thuật ngữ](../13-glossary.md) (EN) | Thuật ngữ | người mới |

(EN): trang chưa có bản tiếng Việt, link tới bản tiếng Anh.

Các phần khác (tiếng Anh):

- [Architecture Decision Records](../adr/README.md)
- [Spikes](../spikes/README.md): các cuộc điều tra có giới hạn thời gian
- [Vibe coding playbook](../vibe/README.md) và [prompt library](../vibe/prompt-library.md)
- [Capstone report mapping](../capstone/report-mapping.md): tài liệu này ánh xạ thế nào vào các báo cáo capstone

## Bản dịch

Bản tiếng Việt nằm trong `docs/vi/`, cùng tên file với bản tiếng Anh, và README ở gốc repo có `README.vi.md`. Tiếng Anh là bản gốc, là nguồn sự thật. Mỗi trang đã dịch bắt đầu bằng một dòng link tới phiên bản ngôn ngữ còn lại, và mỗi trang của site HTML có nút chuyển EN | VI. `make docs-check` báo lỗi khi một bản dịch không có bản gốc tiếng Anh, khi dòng chuyển ngôn ngữ bị thiếu hoặc sai, khi một trang tiếng Việt có link hỏng, hoặc khi danh sách References khác với bản tiếng Anh (LC-056).

## Quy ước ID

| Tiền tố | Ý nghĩa | Ví dụ |
|---|---|---|
| `FR-xx` / `NFR-xx` | Yêu cầu chức năng / phi chức năng | FR-32 |
| `F-<LAYER>-nn` | Lỗi trong danh mục (các tầng API, INF, GPU, MDL, COM) | F-MDL-03 |
| `C-nn` | Loại canary probe | C-03 |
| `LC-xxx` | Thẻ công việc trong backlog | LC-033 |
| `RQn` | Câu hỏi nghiên cứu | RQ2 |
| `ADR-nnnn` | Quyết định kiến trúc | ADR-0002 |

## Tóm tắt

**LLM-Chaos** là bộ công cụ chaos engineering cho hệ thống phục vụ LLM (bắt đầu với vLLM). Công cụ cố ý gây lỗi ở năm tầng: API, hạ tầng, GPU, trạng thái model (trọng số, KV cache, prefix cache) và giao tiếp đa GPU. Song song, một hệ thống **canary** liên tục gửi các truy vấn kiểm tra có đáp án biết trước để phát hiện **lỗi im lặng**. Đây là loại lỗi mà server vẫn trả `200 OK`, độ trễ bình thường, dashboard vẫn xanh, nhưng câu trả lời đã sai.

- **Điểm mới:** đưa lỗi vào bên trong engine suy luận (lật bit KV cache, đầu độc prefix cache dùng chung, làm chậm một rank tensor-parallel), kết hợp với lớp phát hiện ở mức vận hành (Prometheus, Grafana, cảnh báo) và một nghiên cứu đánh giá có số liệu (tỉ lệ phát hiện, thời gian phát hiện, tỉ lệ báo động giả, chi phí).
- **Demo chính:** đầu độc prefix cache của system prompt. Dashboard "Classic health" vẫn xanh, dashboard "Canary truth" chuyển đỏ trong vài chục giây, rồi hệ thống tự phục hồi.
- **Cách làm việc:** mọi việc đi theo thẻ `LC-xxx` trong [Backlog](09-backlog.md). Vibe coding theo [playbook](../vibe/README.md), quy tắc cho AI nằm ở `AGENTS.md`.
