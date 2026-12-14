# `faults/gpu`: GPU faults (executed by the node agent)

| Type | Catalog ID | Priority | Card |
|---|---|---|---|
| `gpu.compute_hog` | F-GPU-01 | MVP | LC-022 |
| `gpu.memory_pressure` | F-GPU-02 | Should | LC-022 |
| `gpu.throttle` | F-GPU-03 | Should | LC-043 |

- `compute_hog` starts a separate process that keeps the target GPU busy at a configurable duty cycle. It needs no root.
- `memory_pressure` allocates VRAM outside the engine. vLLM pre-allocates its KV pool, so this mostly affects restarts and scale-up, which is the documented expectation.
- `throttle` uses `nvidia-smi` clock locks or a power limit. It needs root, support varies by GPU and driver, and LC-007 checks feasibility. Recovery must reset the clocks and the power limit even if the agent crashes: persist the original values to disk before changing them.
