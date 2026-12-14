# 13 · Glossary

| Term | Meaning |
|---|---|
| **Blast radius** | The part of the system an experiment can affect. Keep it minimal. |
| **Bit flip** | Inverting one bit of a stored value. For floats, the sign, exponent or mantissa bit matters (see the [fault catalog](04-fault-catalog.md#dtype-aware-bit-positions)). |
| **Block / KV block** | Fixed-size chunk of the paged KV cache holding the keys and values of N tokens for every layer. |
| **Block table** | The per-request mapping from logical token positions to physical KV blocks. |
| **Cache salt (`cache_salt`)** | A vLLM request parameter mixed into the prefix-cache hash, so that only requests with the same salt share cached blocks. We use a random salt to force a fresh computation. |
| **Canary** | A synthetic request with a verifiable expected result, sent continuously to judge output correctness. |
| **Chaos engineering** | Experimenting on a system to build confidence in its resilience to real-world faults. |
| **CUDA graph** | A captured GPU work sequence that is replayed without Python. Python hooks inside the forward pass do not run during replay. |
| **CUSUM / EWMA** | Change-detection algorithms: cumulative sum, and exponentially weighted moving average. |
| **Dead-man switch** | Faults recover on their own if the controller stops renewing the lease. |
| **DCGM** | NVIDIA Data Center GPU Manager: GPU telemetry, health checks and diagnostics. |
| **Eager mode** | Running vLLM with `--enforce-eager`, which disables CUDA graphs. |
| **FCP** | Fault Control Protocol: our HTTP/JSON API between the orchestrator and the injectors. |
| **Golden set** | A file of canary probes with expected answers and calibration data. |
| **High-margin probe** | A probe whose generated tokens are each far ahead of the runner-up token, so it is robust to numerical noise. |
| **Injector** | A process that executes faults: the proxy, the node agent or the engine plugin. |
| **Lab guard** | A safety check that refuses injection outside allow-listed lab targets. |
| **Lease / TTL** | The time limit of an active fault. It is renewed by heartbeats and recovered automatically on expiry. |
| **Loud fault** | A fault that classic monitoring notices (errors, latency, health checks). |
| **Prefix caching** | Reusing the KV blocks of identical prompt prefixes across requests. |
| **Prompt logprobs** | The log-probabilities of the prompt tokens. vLLM returns them through `prompt_logprobs`. |
| **Safe point** | The moment between two engine steps when no kernel uses the tensors we modify. |
| **SDC** | Silent data corruption: hardware produces wrong results without signalling an error. |
| **Silent fault** | A fault that classic monitoring misses, while the output is wrong. |
| **Steady state** | The measurable normal behaviour that a chaos experiment's hypothesis refers to. |
| **Straggler** | A rank that is slower than its peers and delays every collective. |
| **Tensor parallelism (TP)** | Splitting each layer's weights across GPUs, with an all-reduce per layer. |
| **TTD** | Time-to-detect: from injection to the first alert. |
| **Undo log** | Recorded original values that allow bit-exact recovery. |
| **Vibe coding** | Building software by directing AI coding agents with specs and prompts, under human review. |
