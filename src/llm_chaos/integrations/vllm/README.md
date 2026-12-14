# `llm_chaos.integrations.vllm`: engine plugin

> Status: not implemented · Cards: LC-005 (spike), LC-030, LC-031..033, LC-042 · Owner: R2 · ADRs: 0002, 0006 (after the spike)

## Purpose

This is the in-process injector for model-state and communication faults. It is installed into the vLLM image and loaded through the `vllm.general_plugins` entry point, which vLLM calls in **every process it starts**.

## Design (to be confirmed by spike LC-005, and recorded in ADR-0006)

1. `register()` runs in every vLLM process. It must be cheap and must **only activate in worker processes**, those that own a GPU and a model runner. In the API server and engine-core processes it does nothing.
2. In each worker, the plugin starts an FCP server on `LLMCHAOS_ENGINE_FCP_PORT_BASE + rank`, in a background thread.
3. Fault commands go into a thread-safe queue. They are **applied at a safe point**: a thin wrapper around the worker's per-step execution drains the queue before the next forward step. Tensors are never touched concurrently with a running step.
4. Tensor access:
   - weights: `model.named_parameters()` on the worker's model (this rank's shard under TP);
   - KV cache: the per-layer KV tensors held by the worker's model runner, with the block layout from the per-step input batch or block table;
   - prefix-cache blocks: identify the blocks of a *target prefix* (a request whose prompt tokens start with a marker or prefix) at the step that completes its prefill, then corrupt them so that later requests reuse the poisoned blocks.
5. When no fault is queued, the per-step overhead is a single cheap check: an `if queue.empty()` test, or an atomic flag.

## Questions the spike must answer (LC-005)

- Exact pinned vLLM version, and the V1 engine process layout. Which process does `register()` run in?
- Where the worker keeps the KV cache tensors (attribute path), and their shape and dtype per attention backend.
- How to map `request_id` to block ids inside the worker at a safe point.
- The hook point for "before each step" that also works with CUDA graphs.
- Whether dev-mode endpoints (`/reset_prefix_cache`, and any RPC endpoint) exist in the pinned version.

## Rules

- Cite the vLLM source file and version for every internal you use.
- Never import vllm or torch at module top level, so that `register()` stays importable in every process.
- All executors are reversible or transient and are registered with the lease manager.

## Tests

`tests/gpu/vllm/`: start vLLM with the plugin on a small model, inject, check the effect, recover, and check bit-exact restoration for weights.
