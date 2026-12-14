# Capstone report mapping

FPT University capstone projects usually deliver a series of reports. The list below follows the common structure. **Check it against the template your department issues this semester** and adjust the mapping. The point is that the reports are *assembled* from these living docs, not written from scratch at the end.

| Report | Typical content | Source docs | Owner | Due (week) |
|---|---|---|---|---|
| Report 1: Introduction | problem, related work, proposed solution, scope, team | [00 charter](../00-project-charter.md), [01 background](../01-background-related-work.md) | R5 + R1 | W2 |
| Report 2: Project management plan | WBS, schedule, roles, risks, process, tools | [08 roadmap](../08-roadmap.md), [09 backlog](../09-backlog.md), [12 risks](../12-risks.md), [vibe playbook](../vibe/README.md) | R5 | W3 |
| Report 3: Software requirement specification | actors, use cases, FR/NFR | [02 requirements](../02-requirements.md), [06 spec](../06-experiment-spec.md) | R1 | W4 |
| Report 4: Software design description | architecture, components, interfaces, data, decisions | [03 architecture](../03-architecture.md), [04 faults](../04-fault-catalog.md), [05 canary](../05-canary-detection.md), [ADRs](../adr/README.md) | R1 + R2 + R3 | W7 |
| Report 5: Test documentation | test plan, test cases, results | `tests/README.md`, CI reports, [07 evaluation](../07-evaluation-plan.md) (for research results) | R5 | W12 |
| Report 6: User guide / installation | install, configure, run, troubleshoot | [10 dev environment](../10-dev-environment.md), `docs/user-guide.md` (LC-054) | R4 + R5 | W13 |
| Report 7: Final report | everything above + evaluation results + conclusions | all + `benchmarks/results/` | all | W14 |

## Tips

- Diagrams: the Mermaid sources in these docs render in the HTML site. Export them as PNG or SVG for Word or LaTeX (mermaid.live, or the Mermaid CLI).
- Keep a single bibliography (`docs/references.bib`, LC-002) and cite from it in every report.
- Freeze a copy of the docs at each report deadline with a git tag (`report-1`, `report-2`, …) so reviewers can see what was submitted.
- Write the AI-assistance disclosure as FPT requires: which tools, for what, and how outputs were reviewed. The PR "AI assistance" sections are the raw evidence.
