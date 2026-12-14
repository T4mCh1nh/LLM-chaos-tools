# `llm_chaos.integrations.vllm`: engine plugin

> Status: not implemented (design in ADR-0006) · Cards: LC-005 (spike), LC-030, LC-031..033, LC-042 · Owner: R2 · ADRs: 0002, 0006

## Purpose

This is the in-process injector for model-state and communication faults. It is installed into the vLLM image and runs inside **every GPU worker**.

## Design ([ADR-0006](../../../../docs/adr/0006-engine-plugin-hook.md), from spike [LC-005](../../../../docs/spikes/LC-005-vllm-internals.md), vLLM v0.35.0)

1. vLLM is started with `--worker-extension-cls llm_chaos.integrations.vllm.extension.ChaosWorkerExtension`. Its `init_worker_extension(worker)` runs once in each GPU worker after `init_device` (`vllm/v1/worker/worker_base.py:418-425`). At TP=1 that is the EngineCore process; at TP=2 it is each `VllmWorker-{rank}` process.
2. In each worker, the plugin starts an FCP server on `LLMCHAOS_ENGINE_FCP_PORT_BASE + rank`, in a background thread.
3. Fault commands go into a thread-safe queue. `init_worker_extension` wraps the worker instance's `execute_model`; the wrapper records request → block ids from the `SchedulerOutput`, drains the queue, applies the commands **in place on the current CUDA stream**, then calls the original. Tensors are never touched concurrently with a running step, and never reallocated, so CUDA graphs keep working.
4. Tensor access:
   - weights: `worker.model_runner.model.named_parameters()` (this rank's shard under TP). Qwen2 runs on the Transformers backend, with fused `qkv_proj` and `gate_up_proj`;
   - KV cache: `worker.model_runner.kv_caches_by_layer[layer]`, looked up at use time. Logical shape `(num_blocks, num_kv_heads, block_size, 2 * head_size)` with K in `[..., :head_size]` and V in `[..., head_size:]`, block size 64, block 0 is the null block;
   - prefix-cache blocks: the first `len(prefix) // block_size` block ids of a request whose `prompt_token_ids` start with the target prefix, corrupted right after its prefill completes. Later unsalted requests with that prefix reuse the poisoned blocks; salted canary requests do not.
5. When no fault is queued, the per-step overhead is the block bookkeeping plus one empty-queue check.
6. The `vllm.general_plugins` entry point only checks that the running vLLM is the pinned version: with the default `fork` start method its `register()` does not run again in the workers.

Dev-mode endpoints used for recovery and checks: `POST /reset_prefix_cache` (prefix-cache faults) and the `POST /weight_checker` checksums (bit-exact weight restore). See the spike note for the full list.

## Still open (see the spike note)

- Exact Qwen2 parameter names under the Transformers backend, and whether any module stays fp32.
- Whether `torch.compile` captures weights as constants (would break in-place weight flips).

## Rules

- Cite the vLLM source file and version for every internal you use.
- Never import vllm or torch at module top level, so that `register()` stays importable in every process.
- All executors are reversible or transient and are registered with the lease manager.

## Tests

`tests/gpu/vllm/`: start vLLM with the plugin on a small model, inject, check the effect, recover, and check bit-exact restoration for weights.
