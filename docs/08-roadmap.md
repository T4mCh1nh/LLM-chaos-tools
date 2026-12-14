# 08 · Roadmap

Fourteen weeks, five milestones, two-week sprints. **Week 1 is assumed to be 2027-01-04.** Shift the dates to the real FPT semester, and insert the **Tết break** (Lunar New Year 2027 falls on 2027-02-06) by pushing M2 and later back by its length.

## Milestones

| Milestone | Weeks | Goal | Exit demo | Cards |
|---|---|---|---|---|
| **M0 Foundations** | W1–W2 | Tooling, lab stack, risk-killing spikes | vLLM + Grafana running; spike notes answered; ADR-0002/0006 drafted | LC-001..007 |
| **M1 Core + loud faults + canary v1** | W3–W5 | Spec, FCP, safety, orchestrator, proxy, node agent, golden and fingerprint probes | `llmchaos run 00-smoke-latency.yaml` and `40-process-kill.yaml` end to end, with a report | LC-010..023 |
| **M2 Silent faults** | W6–W8 | Engine plugin; weight, KV and prefix faults; prefix-differential probe; detectors | **Mid-term demo:** prefix-cache poisoning, dashboard green, canary red, auto-recovery | LC-030..038 |
| **M3 Platform & distributed** | W9–W11 | k3s, network and pod faults, TP=2 comm faults, throttle, orchestrator v2, report, hardening | experiments running on k3s; TP=2 straggler; full HTML report | LC-040..047 |
| **M4 Evaluation & release** | W12–W14 | Campaigns, analysis, packaging, docs, final demo | evaluation figures; release candidate; final defence rehearsal | LC-050..055 |

```mermaid
gantt
  title LLM-Chaos plan (W1 = 2027-01-04, shift to the real semester)
  dateFormat YYYY-MM-DD
  axisFormat %d/%m
  section M0 Foundations
  Tooling + docs pipeline        :m0a, 2027-01-04, 7d
  Lab stack + vLLM baseline      :m0b, 2027-01-04, 14d
  Spikes (vLLM, nondeterminism, GPU) :m0c, 2027-01-06, 12d
  section M1 Core + canary v1
  Spec, registry, FCP, safety    :m1a, 2027-01-18, 10d
  Orchestrator + CLI             :m1b, after m1a, 9d
  Proxy + node agent + loadgen   :m1c, 2027-01-18, 17d
  Canary v1 (golden, fingerprint):m1d, 2027-01-18, 19d
  M1 demo                        :milestone, 2027-02-05, 0d
  section M2 Silent faults
  Engine plugin skeleton         :m2a, 2027-02-08, 7d
  Weight / KV / prefix faults    :m2b, after m2a, 12d
  Prefix-diff probe + detectors  :m2c, 2027-02-08, 17d
  Mid-term demo                  :milestone, 2027-02-26, 0d
  section M3 Platform
  k3s + network/pod faults       :m3a, 2027-03-01, 14d
  TP=2 comm faults + throttle    :m3b, 2027-03-01, 14d
  Orchestrator v2 + report + hardening :m3c, 2027-03-01, 19d
  section M4 Evaluation & release
  Campaign runner                :m4a, 2027-03-22, 5d
  Run campaigns + analysis       :m4b, after m4a, 12d
  Packaging + docs + reports     :m4c, 2027-03-29, 12d
  Final demo rehearsal           :milestone, 2027-04-09, 0d
```

## Sprint cadence

| Sprint | Weeks | Focus | Review checkpoint |
|---|---|---|---|
| S1 | W1–2 | M0 | supervisor: scope + architecture sign-off |
| S2 | W3–4 | M1 core | internal demo: spec → inject → recover with a dummy fault |
| S3 | W5–6 | M1 finish, M2 start | M1 demo |
| S4 | W7–8 | M2 | **mid-term review** |
| S5 | W9–10 | M3 | k3s + TP=2 demo |
| S6 | W11–12 | M3 finish, M4 start | feature freeze (end of W12) |
| S7 | W13–14 | M4 | code freeze (mid W14), final rehearsal |

Ceremonies (light Scrum, run by R5):

- **Planning** (Monday, 45 min): pull cards from the backlog and assign owners.
- **Async daily** in the team chat: yesterday, today, blockers, card IDs.
- **Review + retro** (end of sprint, 60 min): demo from `main`, update the risk register.
- **Supervisor sync** every 2 weeks: show the demo, decisions, risks.

## Critical path and parallel tracks

```mermaid
flowchart LR
  A["LC-003 vLLM baseline"] --> B["LC-005 spike: internals"] --> C["LC-030 engine plugin"] --> D["LC-031..033 model faults"] --> E["LC-038 mid-term demo"] --> F["LC-051 campaigns"]
  G["LC-010..013 spec, faults, FCP, safety"] --> H["LC-014 orchestrator"] --> E
  I["LC-006 nondeterminism spike"] --> J["LC-018..020 canary v1"] --> K["LC-034 prefix-diff"] --> E
```

The **engine track** (R2) is the critical path. If LC-005 slips past W3, cut F-MDL-02 (KV flips) before F-MDL-03 (prefix-cache corruption), because the demo depends on F-MDL-03.

## Scope cut order (if late)

1. Could items: F-MDL-04, F-COM-03, RQ4.
2. `gpu.throttle` (LC-043), `cross_replica` (LC-046).
3. k3s deployment (LC-040/041): stay on compose and use process kill instead of pod kill.
4. TP=2 (LC-042).
5. **Never cut:** the safety layer, the prefix-cache fault, the prefix-differential probe, the evaluation of RQ1–RQ3, the docs.
