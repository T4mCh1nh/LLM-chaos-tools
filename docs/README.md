**English** | [Tiếng Việt](vi/README.md)

# LLM-Chaos documentation

> Chaos engineering for LLM serving. LLM-Chaos injects realistic hardware and software faults into an inference stack (vLLM) and checks whether your monitoring would notice. Canary probes catch the *silent* failures that dashboards miss.

**Status:** pre-implementation (specs + structure) · **Docs version:** 0.1 · **Last updated:** 2026-12-14

Markdown files in `docs/` are the **source of truth**. The HTML site in `docs/site/` is generated with `make docs` (or `uv run scripts/build_docs.py`). Never edit the HTML by hand.

References live in one bibliography, [`references.bib`](references.bib), and the docs cite them by key, for example `[basiri2016chaos]` (rules in [01](01-background-related-work.md)). `make docs-check` also checks that the citations and the bibliography agree.

## Reading order

| # | Document | Answers | Read it if you are |
|---|---|---|---|
| 00 | [Project charter](00-project-charter.md) | Why, what, who, success criteria | everyone, first |
| 01 | [Background & related work](01-background-related-work.md) | What exists, what the gap is | reviewers, report writers |
| 02 | [Requirements](02-requirements.md) | FR/NFR, use cases, MoSCoW | everyone |
| 03 | [Architecture](03-architecture.md) | Components, FCP protocol, layering, metrics | every developer |
| 04 | [Fault catalog](04-fault-catalog.md) | Every fault: mechanism, params, symptoms, safety | R2, R4 |
| 05 | [Canary & detection](05-canary-detection.md) | How silent failures are detected | R3 |
| 06 | [Experiment spec](06-experiment-spec.md) | YAML schema reference | R1, everyone writing experiments |
| 07 | [Evaluation plan](07-evaluation-plan.md) | Research questions, metrics, campaigns | R5, report writers |
| 08 | [Roadmap](08-roadmap.md) | Milestones, sprints, checkpoints | everyone |
| 09 | [Backlog](09-backlog.md) | Task cards `LC-xxx` (input for vibe coding) | everyone, daily |
| 10 | [Dev environment](10-dev-environment.md) | Hardware, setup, ports, env vars | everyone, week 1 |
| 11 | [Demo script](11-demo-script.md) | The defence demo, minute by minute | everyone, before reviews |
| 12 | [Risks & open decisions](12-risks.md) | Risk register, decisions pending | R1, supervisor |
| 13 | [Glossary](13-glossary.md) | Terms | newcomers |

Other sections:

- [Architecture Decision Records](adr/README.md)
- [Spikes](spikes/README.md): time-boxed investigations
- [Vibe coding playbook](vibe/README.md) and [prompt library](vibe/prompt-library.md)
- [Capstone report mapping](capstone/report-mapping.md): how these docs map to the capstone reports

## Translations

Vietnamese versions live in [`vi/`](vi/README.md), with the same file names, and the root README has `README.vi.md`. English is the original and the source of truth. Every translated page starts with a line that links to its other version, and the HTML site has an EN | VI switch on every page. `make docs-check` fails on a translation with no English original, a missing or wrong switch line, a broken link in a Vietnamese page, or a References list that differs from the English one (LC-056).

## ID conventions

| Prefix | Meaning | Example |
|---|---|---|
| `FR-xx` / `NFR-xx` | Functional / non-functional requirement | FR-32 |
| `F-<LAYER>-nn` | Fault in the catalog (layers API, INF, GPU, MDL, COM) | F-MDL-03 |
| `C-nn` | Canary probe kind | C-03 |
| `LC-xxx` | Task card in the backlog | LC-033 |
| `RQn` | Research question | RQ2 |
| `ADR-nnnn` | Architecture decision | ADR-0002 |

## Tóm tắt tiếng Việt

**LLM-Chaos** là bộ công cụ chaos engineering cho hệ thống phục vụ LLM (bắt đầu với vLLM). Công cụ cố ý gây lỗi ở năm tầng: API, hạ tầng, GPU, trạng thái model (trọng số, KV cache, prefix cache) và giao tiếp đa GPU. Song song, một hệ thống **canary** liên tục gửi các truy vấn kiểm tra có đáp án biết trước để phát hiện **lỗi im lặng**. Đây là loại lỗi mà server vẫn trả `200 OK`, độ trễ bình thường, dashboard vẫn xanh, nhưng câu trả lời đã sai.

- **Điểm mới:** đưa lỗi vào bên trong engine suy luận (lật bit KV cache, đầu độc prefix cache dùng chung, làm chậm một rank tensor-parallel), kết hợp với lớp phát hiện ở mức vận hành (Prometheus, Grafana, cảnh báo) và một nghiên cứu đánh giá có số liệu (tỉ lệ phát hiện, thời gian phát hiện, tỉ lệ báo động giả, chi phí).
- **Demo chính:** đầu độc prefix cache của system prompt. Dashboard "Classic health" vẫn xanh, dashboard "Canary truth" chuyển đỏ trong vài chục giây, rồi hệ thống tự phục hồi.
- **Cách làm việc:** mọi việc đi theo thẻ `LC-xxx` trong [Backlog](09-backlog.md). Vibe coding theo [playbook](vibe/README.md), quy tắc cho AI nằm ở `AGENTS.md`.
