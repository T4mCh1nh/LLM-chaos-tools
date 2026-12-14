# `faults/comm`: communication faults (executed inside the vLLM workers, TP ≥ 2)

| Type | Catalog ID | Priority | Card |
|---|---|---|---|
| `comm.straggler` | F-COM-01 | Should | LC-042 |
| `comm.allreduce_delay` | F-COM-02 | Should | LC-042 |
| `comm.allreduce_corrupt` | F-COM-03 | Stretch | n/a |

Watch out for CUDA graphs. During graph replay, Python-level wrappers inside the model forward **do not run**.

- `comm.straggler` delays one rank *before each step*. It works with CUDA graphs enabled.
- `comm.allreduce_delay` and `comm.allreduce_corrupt` wrap the tensor-parallel all-reduce and need `--enforce-eager`. The executor must check for eager mode and reject the fault otherwise.
