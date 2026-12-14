# 00 · Project charter

| Field | Value |
|---|---|
| Project | **LLM-Chaos**: chaos engineering and silent-failure detection for LLM serving |
| Type | Capstone project · open-source library + research evaluation |
| Direction | DevOps / SRE × LLM inference |
| Duration | 14 weeks (one semester) + defence |
| Team | one developer, who owns all five workstreams R1–R5 below |
| Hardware | 1–2 NVIDIA GPUs with 24 GB (lab or rented) + a k3s node |
| Status | Pre-implementation; this charter is v0.1 |

## Problem statement

LLM serving stacks fail in ways that classic monitoring does not see.

1. **Hardware silently corrupts data.** Fleet-scale studies from Google ("Cores that don't count") and Meta ("Silent Data Corruptions at Scale") show that CPUs and accelerators sometimes compute wrong results without raising any error. Large training runs report GPU-related interruptions and silent corruption as routine events.
2. **LLM serving keeps a lot of mutable state on the GPU.** Weights, the paged KV cache and the **shared prefix cache** live in GPU memory for hours. When a shared prefix block is corrupted, *every* request that reuses that prefix is affected. With vLLM-style automatic prefix caching, that can be every request that carries the product's system prompt.
3. **Corruption usually looks healthy.** The server returns `200 OK`, latency is normal and GPU utilisation is normal, while the text is fluent but wrong. Health checks, SLO alerts and GPU telemetry all stay green.
4. **Today's chaos tools cannot express these faults.** Chaos Mesh, LitmusChaos, Chaos Toolkit and Toxiproxy work at the pod, process and network level and treat the engine as a black box. DNN fault injectors (PyTorchFI, NVBitFI, TensorFI) work in offline research harnesses, not in a live serving stack with operations tooling.

## Vision

> One YAML file breaks your inference stack in a controlled, reversible way, and one dashboard shows whether you would have noticed.

## Objectives

| ID | Objective | Measured by |
|---|---|---|
| O1 | Build a **fault library** with ≥ 12 fault types across 5 layers, including ≥ 3 silent model-state faults inside vLLM | fault catalog implemented and tested |
| O2 | Build a **canary detection subsystem** with ≥ 4 probe kinds and ≥ 2 change detectors | evaluation results (RQ2) |
| O3 | Build an **experiment runner**: declarative YAML, steady-state hypothesis, auto-abort, guaranteed recovery, reproducible with a seed | integration tests + demo |
| O4 | Run an **evaluation study** that answers RQ1–RQ3 with repeated, seeded runs | evaluation report + data |
| O5 | Make an **open-source release**: pip-installable, docker images, quickstart ≤ 15 min on 1 GPU (model download excluded) | release checklist |

Detection targets for O2. They are **hypotheses**, to be re-baselined after the spikes in M0:

- recall ≥ 90 % for *harmful* persistent silent faults (weight and prefix-cache corruption);
- median time-to-detect ≤ 60 s;
- ≤ 1 false alert per 24 h under fault-free load;
- canary overhead ≤ 5 % of throughput at the default probe rate.

## Scope

**In scope (v1)**

- vLLM (one pinned version), OpenAI-compatible API, decoder-only models ≤ 8 B parameters, bf16/fp16.
- Single node with 1–2 GPUs; tensor parallelism TP=2 for communication faults.
- Docker Compose lab stack; k3s deployment for pod and network faults.
- Prometheus + Grafana observability; CLI; HTML/JSON reports.

**Out of scope (non-goals)**

- Training-time faults and fault-tolerant training.
- Multi-node clusters and pipeline parallelism (designed for, not built).
- Other engines (SGLang, TensorRT-LLM, TGI). The architecture keeps an engine-adapter seam, but only vLLM is implemented.
- Real attacks: we simulate the *effects* of bit flips and do not implement Rowhammer or other exploits.
- Fixing vLLM itself or proposing new hardware ECC schemes.
- A custom web UI. Grafana and the HTML report are the interfaces (ADR-0004).

## Deliverables

1. `llm-chaos` Python package + images (engine with plugin, control plane, node agent).
2. Fault catalog, canary sets and example experiments.
3. Grafana dashboards and alert rules.
4. Evaluation dataset (run summaries) + analysis + figures.
5. Documentation: this site (MD + HTML), user guide and the capstone reports (see [capstone mapping](capstone/report-mapping.md)).
6. Demo: a live script and a recorded backup.

## Team and workstreams

The project is built by **one developer**. The labels R1–R5 are kept as **workstreams**, not people: every card, doc and risk still names the workstream it belongs to, which keeps the backlog organised by area. The same person owns all of them.

| Workstream | Covers | Main packages | Also |
|---|---|---|---|
| **R1** Tech lead / Core | architecture, spec, orchestrator, CLI, safety, code review gate | `spec`, `control`, `safety`, `orchestrator`, `cli` | release |
| **R2** Engine & GPU | vLLM internals, engine plugin, model and comm faults | `integrations/vllm`, `faults/model`, `faults/comm` | sensitivity study |
| **R3** Detection | canary probes, golden sets, detectors, statistics | `canary` | evaluation analysis |
| **R4** Platform / SRE | proxy, node agent, compose/k8s, Prometheus/Grafana | `proxy`, `node_agent`, `k8s`, `observability`, `deploy` | demo stack |
| **R5** QA, evaluation & docs (Scrum master) | load generator, evaluation campaigns, reports, docs, sprint process | `loadgen`, `report`, `benchmarks`, `docs` | capstone reports |

Working alone changes three things: there is no second reviewer (self-review against the Definition of Done, plus CI), the sprint ceremonies shrink to a weekly self-check, and the scope in [02 requirements](02-requirements.md) must be re-cut to what one person can deliver in 14 weeks (OD-02).

## Stakeholders

| Stakeholder | Interest |
|---|---|
| Supervisor | scientific quality, progress, feasibility |
| Capstone committee | problem significance, novelty, working product, documentation |
| Target users | ML platform engineers and SREs who run self-hosted LLMs |
| Open-source community (later) | a usable tool, clear extension points |

## Assumptions

- The developer gets at least one 24 GB GPU host with root access by week 2 (needed for GPU throttling and the node agent). If only rented containers without root are available, `gpu.throttle` drops to "Could".
- The developer is comfortable with Python. CUDA kernel programming is **not** required, because all injection is done from Python/PyTorch at safe points.
- AI coding assistants are allowed and used under the rules in `AGENTS.md`.

## Success criteria (definition of project success)

1. The demo scenario ([11-demo-script.md](11-demo-script.md)) runs live: the silent fault is detected only by the canary, and the system recovers automatically.
2. All Must requirements in [02-requirements.md](02-requirements.md) are implemented and tested.
3. The evaluation answers RQ1–RQ3 with ≥ 5 seeded repetitions per configuration.
4. A new user can run the quickstart in ≤ 15 minutes on a fresh GPU host (model download excluded).
5. The documentation is complete, and the MD and HTML stay in sync (CI check).
