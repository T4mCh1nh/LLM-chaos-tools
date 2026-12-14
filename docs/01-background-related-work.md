# 01 · Background & related work

> **Citation hygiene:** every reference must be checked (authors, venue, year, link) before it goes into a capstone report. Entries marked ⚠ come from the ideation sheet or from memory and are **unverified**. R5 owns the check (card LC-002).

## Chaos engineering

Chaos engineering is the discipline of experimenting on a system to build confidence that it can withstand turbulent conditions in production. Its core loop is:

1. define a measurable **steady state**;
2. form a hypothesis that it holds during a real-world event;
3. inject that event with a minimal **blast radius**;
4. try to disprove the hypothesis;
5. automate the experiment.

References:

- Basiri, A. et al., "Chaos Engineering", *IEEE Software* 33(3), 2016.
- Principles of Chaos Engineering, principlesofchaos.org.

**Tools.** Netflix Chaos Monkey (instance termination); **Chaos Mesh** and **LitmusChaos** (CNCF projects: pod, network, IO, stress, time and kernel faults on Kubernetes); **Chaos Toolkit** (declarative experiments with steady-state hypothesis, method and rollbacks, which is the closest model for our spec format); **Toxiproxy** (TCP proxy that simulates network conditions); cloud services such as AWS Fault Injection Service and Azure Chaos Studio.

**What they cannot do for LLM serving.** These tools operate at the container, OS and network level and treat the inference engine as a black box. They have no notion of a KV block, a prefix-cache entry, a weight shard or a tensor-parallel all-reduce, and their probes check availability and latency, not the *correctness of generated text*.

A newer group of tools applies chaos ideas to **LLM applications and agents**: injecting API timeouts, rate limits or malformed responses on the client side. They test how the *application* copes with a misbehaving model API, not how the *serving stack* fails.

## Silent data corruption (SDC) in hardware

- Hochschild, P. H. et al., "Cores that don't count", *HotOS* 2021 (Google). Mercurial cores produce wrong results without errors.
- Dixit, H. D. et al., "Silent Data Corruptions at Scale", 2021, and "Detecting Silent Data Corruptions in the Wild", 2022 (Meta). SDC appears at fleet scale and needs dedicated detection.
- Llama Team, "The Llama 3 Herd of Models", 2024. Reports frequent hardware-related interruptions during large-scale training, including GPU failures and silent data corruption.
- GPU memory bit flips through Rowhammer-style effects on GDDR memory have been demonstrated against ML workloads (e.g. "GPUHammer", 2025 ⚠). This motivates bit-flip fault models for model state.
- ⚠ "Understanding Silent Data Corruption in LLM Training", 2025: SDC effects on LLM *training*. We focus on *serving*.
- NVIDIA DCGM provides health checks and diagnostics (XID errors, ECC counters). They catch reported hardware errors, not silent wrong results.

## Fault injection for deep learning

| Tool | Level | Typical use |
|---|---|---|
| PyTorchFI (Mahmoud et al., DSN-W 2020) | runtime perturbation of PyTorch neurons and weights | DNN resilience studies |
| TensorFI (Chen et al., ISSRE 2020) | TensorFlow graph operators | resilience studies |
| NVBitFI (Tsai et al., DSN 2021) | GPU instruction-level via binary instrumentation | architecture-level vulnerability |
| GoldenEye (Mahmoud et al., DSN 2022) | numerical formats in DNN accelerators | number-format resilience |
| Li et al., SC 2017 | error propagation in DNN accelerators | foundational analysis |

These are **offline research harnesses**. They run a model in one process and measure accuracy. They do not target LLM serving structures (paged KV cache, shared prefix cache, continuous batching, TP collectives), do not run against a live server under load, and do not integrate with operations tooling (metrics, alerts, dashboards).

## LLM serving internals that matter for faults

- **PagedAttention / vLLM** (Kwon et al., SOSP 2023). The KV cache is split into fixed-size blocks indexed by per-request block tables. Faults can target specific blocks, layers and K/V tensors.
- **Automatic prefix caching** (vLLM) and **RadixAttention** (SGLang; Zheng et al., 2024). Identical prefixes share KV blocks across requests. One corrupted shared block can therefore affect many requests, until eviction or a cache reset. vLLM also supports a per-request `cache_salt` that isolates cache sharing. We use it to force a *fresh* computation for differential canaries.
- **Tensor parallelism** (Megatron-LM; Shoeybi et al., 2019). Every layer performs all-reduces across GPUs, so a slow or faulty rank slows down or corrupts all of them.
- **CUDA graphs.** vLLM captures decode steps as CUDA graphs. Python hooks inside the forward pass do not run during graph replay, which constrains *where* faults can be injected (see the architecture doc).
- **Fault tolerance in LLM serving.** DéjàVu (Strati et al., ICML 2024) streams and replicates the KV cache for fast recovery from failures. It addresses *fail-stop* failures, while we address *silent* ones.
- ⚠ Ideation-sheet papers on bit flips in shared KV caches and on KV block hijacking ("Bit-flip shared KV", "BlockJack"). Verify the exact titles and claims before citing.

## Nondeterminism of LLM inference

Even at temperature 0, LLM outputs can change with batch size and concurrent load, because GPU kernels are not batch-invariant (Thinking Machines Lab, "Defeating Nondeterminism in LLM Inference", 2025). This directly affects canary design. A naive "same prompt → same answer" check produces false alarms under load. Our answer is high-margin probe selection, calibration under load, and tolerance bands on logprobs ([05-canary-detection.md](05-canary-detection.md)).

## Monitoring LLM serving today

Typical production monitoring combines engine metrics (vLLM's Prometheus endpoint: queue length, KV usage, latency histograms), GPU telemetry (DCGM exporter), gateway metrics (status codes, latency) and offline or periodic quality evaluations of application outputs. None of these is a *continuous, infrastructure-level correctness signal* that is tied to the serving stack and can localise a failing replica or cache.

## Gap analysis

| Capability | Chaos Mesh / Litmus | Chaos Toolkit | Toxiproxy | PyTorchFI / NVBitFI | DCGM diag | **LLM-Chaos** |
|---|---|---|---|---|---|---|
| Infra faults (pod, process, network) | ✅ | ✅ (drivers) | network only | ❌ | ❌ | ✅ |
| In-engine model-state faults (weights, KV, prefix cache) | ❌ | ❌ | ❌ | partial (weights/neurons, offline) | ❌ | ✅ |
| Aware of LLM serving structures (blocks, prefix sharing, TP) | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Detects *silent* wrong output | ❌ | ❌ | ❌ | offline accuracy only | hardware tests only | ✅ (canary) |
| Runs against a live server under load | ✅ | ✅ | ✅ | ❌ | maintenance mode | ✅ |
| Ops integration (Prometheus, Grafana, alerts) | ✅ | partial | ❌ | ❌ | ✅ (metrics) | ✅ |
| Declarative, reproducible experiments | ✅ | ✅ | ❌ | scripts | ❌ | ✅ |

## Our contributions

- **C1, LLM-aware fault library.** Reversible, seeded, TTL-guarded fault injection inside a production inference engine, covering weights, the paged KV cache, the *shared prefix cache* and TP communication, plus infra, GPU and API faults behind one protocol (FCP).
- **C2, content-level canary detection.** Five probe kinds, including a *prefix-cache differential* probe (cache hit vs `cache_salt`-forced miss) and a high-margin golden-set builder that is robust to inference nondeterminism.
- **C3, empirical study.** Which faults are loud and which are silent, how well canaries detect them versus classic monitoring, and at what cost (RQ1–RQ3).
- **C4, open-source tooling.** CLI, experiment spec, dashboards and reports that an SRE team can adopt.
