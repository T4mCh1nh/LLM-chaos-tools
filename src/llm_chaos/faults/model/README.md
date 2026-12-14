# `faults/model`: model-state faults (executed inside the vLLM workers)

| Type | Catalog ID | Priority | Card |
|---|---|---|---|
| `model.weight_bitflip` | F-MDL-01 | MVP | LC-031 |
| `model.kv_bitflip` | F-MDL-02 | MVP | LC-032 |
| `model.prefix_cache_corrupt` | F-MDL-03 | MVP | LC-033 |
| `model.activation_noise` | F-MDL-04 | Stretch | n/a |

These are the core of the project's novelty. Constraints:

- Executors run in the engine plugin, **at a safe point between forward steps** and never concurrently with a CUDA graph replay or a kernel that reads the tensor being modified.
- Tensor and block access follows the decisions in spike LC-005 (`docs/spikes/`). Cite the vLLM file and version you rely on.
- Bit selection is dtype-aware (`sign`, `exponent_msb`, `exponent`, `mantissa`, `random`, or an explicit index). Reuse `faults/bits.py`.
- Weight flips keep an undo log and restore exactly. KV flips are transient. Prefix-cache corruption persists until eviction or `/reset_prefix_cache`.
