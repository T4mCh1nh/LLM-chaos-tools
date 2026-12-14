# lc005-proof (throwaway, never merged)

Proof plugin for spike LC-005. The procedure and the result table are in
`docs/spikes/LC-005-vllm-internals.md` on main. It only **reads** tensors: it never
writes to weights or the KV cache.
