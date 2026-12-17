**English** | [Tiếng Việt](vi/01-background-related-work.md)

# 01 · Background & related work

> **Citations.** A reference is cited by its key in square brackets, for example [basiri2016chaos]. Every key has an entry in [`docs/references.bib`](references.bib), the single bibliography for these docs and the capstone reports. Each entry was checked on 2026-12-14 (authors, venue, year, DOI or link; card LC-002). To add a reference: open its DOI or publisher page, add the entry to the `.bib` file, cite it here, then run `uv run python scripts/check_citations.py --write`. `make docs-check` fails on a citation without an entry, an entry that nothing cites, or a stale References list.

## Chaos engineering

Chaos engineering is the discipline of experimenting on a system to build confidence that it can withstand turbulent conditions in production [basiri2016chaos] [principles2019chaos]. Its core loop is:

1. define a measurable **steady state**;
2. form a hypothesis that it holds during a real-world event;
3. inject that event with a minimal **blast radius**;
4. try to disprove the hypothesis;
5. automate the experiment.

**Tools.** Netflix [Chaos Monkey](https://github.com/Netflix/chaosmonkey) (instance termination); [**Chaos Mesh**](https://chaos-mesh.org/) and [**LitmusChaos**](https://litmuschaos.io/) (CNCF projects: pod, network, IO, stress, time and kernel faults on Kubernetes); [**Chaos Toolkit**](https://chaostoolkit.org/) (declarative experiments with steady-state hypothesis, method and rollbacks, which is the closest model for our spec format); [**Toxiproxy**](https://github.com/Shopify/toxiproxy) (TCP proxy that simulates network conditions); cloud services such as [AWS Fault Injection Service](https://aws.amazon.com/fis/) and [Azure Chaos Studio](https://azure.microsoft.com/en-us/products/chaos-studio).

**What they cannot do for LLM serving.** These tools operate at the container, OS and network level and treat the inference engine as a black box. They have no notion of a KV block, a prefix-cache entry, a weight shard or a tensor-parallel all-reduce, and their probes check availability and latency, not the *correctness of generated text*.

A newer group of tools applies chaos ideas to **LLM applications and agents**: injecting API timeouts, rate limits or malformed responses on the client side. They test how the *application* copes with a misbehaving model API, not how the *serving stack* fails.

## Silent data corruption (SDC) in hardware

- Google's "Cores that don't count" [hochschild2021cores] describes mercurial cores that produce wrong results without raising errors.
- Meta reports that SDC appears at fleet scale and needs dedicated detection [dixit2021sdc] [dixit2022detecting].
- The Llama 3 report [grattafiori2024llama3] attributes about 78 % of the unexpected interruptions during pre-training to confirmed or suspected hardware issues, and lists silent data corruption among the causes (6 interruptions, 1.4 %).
- GPUHammer [lin2025gpuhammer] is the first Rowhammer attack on an NVIDIA GPU with GDDR6 memory (an A6000). It induces up to 8 bit flips and shows that such flips can cut the accuracy of ML models by up to 80 %. This motivates bit-flip fault models for model state.
- Ma et al. [ma2025sdcllm] compare LLM *training* on healthy nodes and on production nodes with real SDC. SDC can push a model to a different optimum and cause loss spikes. We focus on *serving*.
- [NVIDIA DCGM](https://developer.nvidia.com/dcgm) provides health checks and diagnostics (XID errors, ECC counters). They catch reported hardware errors, not silent wrong results.

## Fault injection for deep learning

| Tool | Level | Typical use |
|---|---|---|
| PyTorchFI [mahmoud2020pytorchfi] | runtime perturbation of PyTorch neurons and weights | DNN resilience studies |
| TensorFI [chen2020tensorfi] | TensorFlow graph operators | resilience studies |
| NVBitFI [tsai2021nvbitfi] | GPU instruction-level via binary instrumentation | architecture-level vulnerability |
| GoldenEye [mahmoud2022goldeneye] | numerical formats in DNN accelerators | number-format resilience |
| Li et al. [li2017dnnerror] | error propagation in DNN accelerators | foundational analysis |

These are **offline research harnesses**. They run a model in one process and measure accuracy. They do not target LLM serving structures (paged KV cache, shared prefix cache, continuous batching, TP collectives), do not run against a live server under load, and do not integrate with operations tooling (metrics, alerts, dashboards).

## LLM serving internals that matter for faults

- **PagedAttention / vLLM** [kwon2023pagedattention]. The KV cache is split into fixed-size blocks indexed by per-request block tables. Faults can target specific blocks, layers and K/V tensors.
- **Automatic prefix caching** (vLLM) and **RadixAttention** (SGLang [zheng2024sglang]). Identical prefixes share KV blocks across requests. One corrupted shared block can therefore affect many requests, until eviction or a cache reset. vLLM also supports a per-request `cache_salt` that isolates cache sharing. We use it to force a *fresh* computation for differential canaries.
- **Tensor parallelism** (Megatron-LM [shoeybi2019megatron]). Every layer performs all-reduces across GPUs, so a slow or faulty rank slows down or corrupts all of them.
- **CUDA graphs.** vLLM captures decode steps as CUDA graphs. Python hooks inside the forward pass do not run during graph replay, which constrains *where* faults can be injected (see the architecture doc).
- **Fault tolerance in LLM serving.** DéjàVu [strati2024dejavu] streams and replicates the KV cache for fast recovery from failures. It addresses *fail-stop* failures, while we address *silent* ones.

## Faults in shared KV caches: the closest prior work

Two lines of work from 2026 study the exact structures we target.

- **Bit flips in shared prefix blocks.** Yamamoto and Matsuura [yamamoto2026bitflip] inject bit flips in software into blocks of vLLM's prefix cache. They report that 13 of the 16 BF16 bit positions give coherent but altered output ("silent divergence"), that only requests sharing the corrupted prefix are affected, and that the damage keeps growing for as long as the block stays cached. As a countermeasure they check a checksum of each prefix block at scheduling time. The extended version [yamamoto2026taskfailures] measures task-level harm on Qwen3-8B and concludes that harmed responses look like ordinary errors, so a flip should be detected by checking cached blocks rather than by monitoring outputs.
- **Block-table corruption.** BlockJack [wang2026blockjack] corrupts block-table entries instead of KV contents, so a request reads another tenant's KV blocks. This leaks the victim's context or steers the victim's answers. The authors demonstrate physical feasibility with Rowhammer and report that vLLM confirmed the issue.

**What this means for LLM-Chaos.** These papers confirm our motivating scenario: prefix-cache corruption is silent, selective and persistent. They also give us fault models to reproduce (`model.prefix_cache_corrupt`, and a block-table variant as a possible new fault). They are security and dependability *studies*. They do not offer a reusable injector with TTL leases, exact undo and a lab guard, they do not cover the other fault layers, and they do not compare continuous detection under load with classic monitoring. Their conclusion that output monitoring is a weak detector directly challenges contribution C2, so the evaluation should include a block-checksum detector as a baseline rather than ignore it. This is open decision OD-09 in [12-risks.md](12-risks.md).

## Nondeterminism of LLM inference

Even at temperature 0, LLM outputs can change with batch size and concurrent load, because GPU kernels are not batch-invariant [he2025nondeterminism]. This directly affects canary design. A naive "same prompt → same answer" check produces false alarms under load. Our answer is high-margin probe selection, calibration under load, and tolerance bands on logprobs ([05-canary-detection.md](05-canary-detection.md)).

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

The shared-KV studies of the previous section are not tools, so they have no column. Their fault-injection code is aware of vLLM's prefix cache and block tables, but it is written for one study at a time.

## Our contributions

- **C1, LLM-aware fault library.** Reversible, seeded, TTL-guarded fault injection inside a production inference engine, covering weights, the paged KV cache, the *shared prefix cache* and TP communication, plus infra, GPU and API faults behind one protocol (FCP).
- **C2, content-level canary detection.** Five probe kinds, including a *prefix-cache differential* probe (cache hit vs `cache_salt`-forced miss) and a high-margin golden-set builder that is robust to inference nondeterminism.
- **C3, empirical study.** Which faults are loud and which are silent, how well canaries detect them versus classic monitoring, and at what cost (RQ1–RQ3).
- **C4, open-source tooling.** CLI, experiment spec, dashboards and reports that an SRE team can adopt.

## References

<!-- references:start (generated from docs/references.bib by `uv run python scripts/check_citations.py --write`; do not edit by hand) -->

- **[basiri2016chaos]** Basiri et al. Chaos Engineering. *IEEE Software 33(3), pp. 35–41*, 2016. [doi:10.1109/MS.2016.60](https://doi.org/10.1109/MS.2016.60)
- **[chen2020tensorfi]** Chen et al. TensorFI: A Flexible Fault Injection Framework for TensorFlow Applications. *2020 IEEE 31st International Symposium on Software Reliability Engineering (ISSRE), pp. 426–435*, 2020. [doi:10.1109/ISSRE5003.2020.00047](https://doi.org/10.1109/ISSRE5003.2020.00047)
- **[dixit2021sdc]** Dixit et al. Silent Data Corruptions at Scale. *arXiv preprint arXiv:2102.11245*, 2021. [doi:10.48550/arXiv.2102.11245](https://doi.org/10.48550/arXiv.2102.11245)
- **[dixit2022detecting]** Dixit et al. Detecting Silent Data Corruptions in the Wild. *arXiv preprint arXiv:2203.08989*, 2022. [doi:10.48550/arXiv.2203.08989](https://doi.org/10.48550/arXiv.2203.08989)
- **[grattafiori2024llama3]** Grattafiori et al. The Llama 3 Herd of Models. *arXiv preprint arXiv:2407.21783 (Llama Team, AI @ Meta)*, 2024. [doi:10.48550/arXiv.2407.21783](https://doi.org/10.48550/arXiv.2407.21783)
- **[he2025nondeterminism]** He and Thinking Machines Lab. Defeating Nondeterminism in LLM Inference. *Thinking Machines Lab: Connectionism (blog), 10 September 2025*, 2025. [doi:10.64434/tml.20250910](https://doi.org/10.64434/tml.20250910) · <https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/>
- **[hochschild2021cores]** Hochschild et al. Cores that don't count. *Proceedings of the Workshop on Hot Topics in Operating Systems (HotOS '21), pp. 9–16*, 2021. [doi:10.1145/3458336.3465297](https://doi.org/10.1145/3458336.3465297)
- **[kwon2023pagedattention]** Kwon et al. Efficient Memory Management for Large Language Model Serving with PagedAttention. *Proceedings of the 29th Symposium on Operating Systems Principles (SOSP '23), pp. 611–626*, 2023. [doi:10.1145/3600006.3613165](https://doi.org/10.1145/3600006.3613165)
- **[li2017dnnerror]** Li et al. Understanding Error Propagation in Deep Learning Neural Network (DNN) Accelerators and Applications. *Proceedings of the International Conference for High Performance Computing, Networking, Storage and Analysis (SC '17)*, 2017. [doi:10.1145/3126908.3126964](https://doi.org/10.1145/3126908.3126964)
- **[lin2025gpuhammer]** Lin et al. GPUHammer: Rowhammer Attacks on GPU Memories are Practical. *34th USENIX Security Symposium (USENIX Security 25)*, 2025. <https://www.usenix.org/conference/usenixsecurity25/presentation/lin-shaopeng>
- **[ma2025sdcllm]** Ma et al. Understanding Silent Data Corruption in LLM Training. *Proceedings of the 63rd Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), pp. 20372–20394*, 2025. [doi:10.18653/v1/2025.acl-long.996](https://doi.org/10.18653/v1/2025.acl-long.996)
- **[mahmoud2020pytorchfi]** Mahmoud et al. PyTorchFI: A Runtime Perturbation Tool for DNNs. *2020 50th Annual IEEE/IFIP International Conference on Dependable Systems and Networks Workshops (DSN-W), pp. 25–31*, 2020. [doi:10.1109/DSN-W50199.2020.00014](https://doi.org/10.1109/DSN-W50199.2020.00014)
- **[mahmoud2022goldeneye]** Mahmoud et al. GoldenEye: A Platform for Evaluating Emerging Numerical Data Formats in DNN Accelerators. *2022 52nd Annual IEEE/IFIP International Conference on Dependable Systems and Networks (DSN), pp. 206–214*, 2022. [doi:10.1109/DSN53405.2022.00031](https://doi.org/10.1109/DSN53405.2022.00031)
- **[principles2019chaos]** Principles of Chaos Engineering authors. Principles of Chaos Engineering. *Web page, last updated March 2019*, 2019. <https://principlesofchaos.org/>
- **[shoeybi2019megatron]** Shoeybi et al. Megatron-LM: Training Multi-Billion Parameter Language Models Using Model Parallelism. *arXiv preprint arXiv:1909.08053*, 2019. [doi:10.48550/arXiv.1909.08053](https://doi.org/10.48550/arXiv.1909.08053)
- **[strati2024dejavu]** Strati et al. DéjàVu: KV-cache Streaming for Fast, Fault-tolerant Generative LLM Serving. *Proceedings of the 41st International Conference on Machine Learning (ICML 2024), PMLR 235, pp. 46745–46771*, 2024. <https://proceedings.mlr.press/v235/strati24a.html>
- **[tsai2021nvbitfi]** Tsai et al. NVBitFI: Dynamic Fault Injection for GPUs. *2021 51st Annual IEEE/IFIP International Conference on Dependable Systems and Networks (DSN), pp. 284–291*, 2021. [doi:10.1109/DSN48987.2021.00041](https://doi.org/10.1109/DSN48987.2021.00041)
- **[wang2026blockjack]** Wang et al. BlockJack: Cross-Tenant Redirection Fault Attacks on Paged KV Cache Address Translation in LLM Serving. *arXiv preprint arXiv:2611.25945*, 2026. [doi:10.48550/arXiv.2611.25945](https://doi.org/10.48550/arXiv.2611.25945)
- **[yamamoto2026bitflip]** Yamamoto and Matsuura. Bit-Flip Vulnerability of Shared KV-Cache Blocks in LLM Serving Systems. *Proceedings of the 23rd International Conference on Security and Cryptography (SECRYPT 2026), Vol. 1, pp. 736–747*, 2026. [doi:10.5220/0015138800004103](https://doi.org/10.5220/0015138800004103)
- **[yamamoto2026taskfailures]** Yamamoto and Matsuura. From Token Changes to Task Failures: Bit Flips in a Shared KV-Cache Block. *arXiv preprint arXiv:2611.22243 (extended version of the SECRYPT 2026 paper)*, 2026. [doi:10.48550/arXiv.2611.22243](https://doi.org/10.48550/arXiv.2611.22243)
- **[zheng2024sglang]** Zheng et al. SGLang: Efficient Execution of Structured Language Model Programs. *Advances in Neural Information Processing Systems 37 (NeurIPS 2024), pp. 62557–62583*, 2024. [doi:10.52202/079017-2000](https://doi.org/10.52202/079017-2000)

<!-- references:end -->
