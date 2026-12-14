# 12 · Risks & open decisions

Reviewed at every sprint retro. P = probability, I = impact (1 low to 3 high). Score = P × I.

## Risk register

| ID | Risk | P | I | Score | Mitigation | Trigger / early signal | Owner |
|---|---|---|---|---|---|---|---|
| RK-01 | vLLM internals change or are harder to hook than expected | 3 | 3 | **9** | pin one version; spike LC-005 in W1–W2; isolate everything in `integrations/vllm`; the prefix fault takes priority over the KV fault | LC-005 not answered by end of W3 | R2 |
| RK-02 | No GPU with root and on time | 2 | 3 | **6** | book the lab GPU in week 1; budget for rental as a fallback; root-only faults are "Should" | no GPU access by W2 | R1 |
| RK-03 | Nondeterminism causes canary false alarms | 3 | 2 | **6** | high-margin selection, calibration under load, tolerance bands; spike LC-006 | false-fail > 0 in the 1 h soak | R3 |
| RK-04 | Injected corruption crashes vLLM (NaN → exceptions) instead of staying silent | 2 | 2 | 4 | tune the bit position and the amount; log the crashes as RQ1 findings; restart automatically | engine restarts during model-fault runs | R2 |
| RK-05 | Scope creep (too many faults or features) | 3 | 2 | **6** | MoSCoW; the scope-cut order in the roadmap; no card means no work | sprint velocity < plan for 2 sprints | R1 |
| RK-06 | Novelty challenged (a similar tool or study appears) | 3 | 2 | **6** | monthly related-work check; emphasise the tool, the multi-layer fault library and detection under load. **Triggered 2026-12-14 (LC-002):** two 2026 studies inject bit flips into vLLM's shared prefix blocks [yamamoto2026bitflip] [yamamoto2026taskfailures] and one corrupts block tables [wang2026blockjack]. Positioning is in doc 01; the baseline question is OD-09 | new tool or study found | R5 |
| RK-07 | Team skill gap in GPU and vLLM internals | 2 | 3 | **6** | spikes, pair programming, vibe coding with strict guardrails, a weekly knowledge share | cards stuck > 1 week | R1 |
| RK-08 | Live demo fails | 2 | 3 | **6** | recorded backup; pre-tested strong variant; failure plan in doc 11 | any failed rehearsal | R5 |
| RK-09 | AI-generated code hides bugs or violates the architecture | 3 | 2 | **6** | AGENTS.md rules; tests required; import-layer CI check; human review of every PR | review finds layer violations | R1 |
| RK-10 | Faults left active on a shared GPU box | 2 | 2 | 4 | TTL leases, panic, state files, a "panic before handover" rule | a leaked fault in the audit log | R1 |
| RK-11 | k8s + GPU setup eats the schedule | 2 | 2 | 4 | compose first; k8s only in M3 and cuttable | LC-040 > 1 week late | R4 |
| RK-12 | Licences of models or datasets | 1 | 2 | 2 | Apache/MIT-licensed models and data; record the licences | n/a | R5 |
| RK-13 | The only developer is unavailable (illness, internship) | 2 | 3 | 6 | the card system, docs and AI agents keep the work resumable; cut Should/Could cards first | a week with no card closed | R5 |

## Open decisions

| ID | Decision | Options | Proposed | Decide by | Status |
|---|---|---|---|---|---|
| OD-01 | License | Apache-2.0 / MIT | **Apache-2.0** (patent grant, CNCF-friendly) | W1 | open |
| OD-02 | Team size and role mapping | 1, 4 or 5 people | **one developer** owning all five workstreams; re-cut the scope to fit | W1 | decided 2026-12-14: one developer; scope re-cut still open |
| OD-03 | GPU source | university lab / rented / own | lab box with root + rental for TP=2 | W1 | open |
| OD-04 | Pinned vLLM version | latest stable at W1 | **v0.35.0**, proposed in LC-003 ([ADR-0002](adr/0002-vllm-first-pinned.md)); fallback v0.34.0 | W2 | proposed: confirm with the baseline run on GPU box A |
| OD-05 | Dev model | Qwen2.5-1.5B-Instruct / newer equivalent | Qwen2.5-1.5B-Instruct | W2 | open |
| OD-06 | Repo hosting and tracker | GitHub org + Projects / GitLab | GitHub (Actions, Projects, Pages for docs/site) | W1 | open |
| OD-07 | Report language | English / Vietnamese | English for reports and code; Vietnamese summary in the README | W1 | open |
| OD-08 | Real semester dates and Tết break | n/a | update the roadmap | W1 | open |
| OD-09 | Detection baseline for prefix-cache faults, given the prior work in doc 01 | canary only / canary + a block-checksum detector as an RQ2 baseline / also a block-table (BlockJack-style) fault | add the block-checksum baseline to RQ2; a block-table fault as **Could** | W3 | open |
