# ADR-0006: Engine plugin hook point and tensor access

- Status: Proposed (from spike LC-005 on 2026-12-14); accepted when the proof plugin run on GPU box A confirms the findings
- Date: 2026-12-14
- Deciders: R1, R2
- Related: LC-005, LC-030..033, LC-042, [ADR-0002](0002-vllm-first-pinned.md), [spike note](../spikes/LC-005-vllm-internals.md)

## Context

The engine plugin must run inside the processes that own the GPU model, apply model-state faults between forward steps, and survive the vLLM v0.35.0 process layout. Spike LC-005 found that:

- `vllm.general_plugins` `register()` runs at most once per process and, with the default `fork` start method, is **not** re-run in the engine core or worker children (`vllm/plugins/__init__.py:77-91`, `vllm/utils/system_utils.py:196-211`).
- At TP=1 the worker lives inside the EngineCore process; at TP=2 each rank has its own `VllmWorker-{rank}` process (`vllm/v1/executor/uniproc_executor.py:54-74`, `vllm/v1/executor/multiproc_executor.py:848-891`).
- vLLM offers a supported worker extension point, `--worker-extension-cls`, whose `init_worker_extension(worker)` runs after `init_device` in every worker (`vllm/v1/worker/worker_base.py:360-388`, `:418-425`).
- KV views are rebuilt when the extensible KV cache grows, at the same addresses (`vllm/v1/worker/extensible_kv_cache.py:499-592`); CUDA graphs replay on fixed addresses (`vllm/compilation/cuda_graph.py:277-280`).

## Decision

1. **Hook:** the engine image starts vLLM with `--worker-extension-cls llm_chaos.integrations.vllm.extension.ChaosWorkerExtension`. All plugin state is created in `init_worker_extension(worker)`, so it exists exactly once per GPU worker, with the rank known, whatever the start method and executor.
2. **Safe point:** `init_worker_extension` wraps the **instance's** `execute_model` (not the class). The wrapper (a) records request → block ids from the `SchedulerOutput`, (b) drains the fault command queue and applies the commands in place on the current CUDA stream, then (c) calls the original method. With no command queued, the cost is one empty-queue check plus the block bookkeeping.
3. **Control:** each worker starts its own FCP server thread on `LLMCHAOS_ENGINE_FCP_PORT_BASE + rank`, as in the architecture. The dev-mode `/collective_rpc` route is not used by the product: it exists only in dev mode and passes only strings.
4. **Tensor access:** weights through `worker.model_runner.model.named_parameters()`; KV through `worker.model_runner.kv_caches_by_layer[name]`, **looked up at the moment of use**. Writes are in place on the existing storage; tensors are never reallocated. The null block 0 and unassigned block ids are never touched.
5. **Prefix-cache targeting:** a target is found by matching `NewRequestData.prompt_token_ids` against the target prefix tokens; its first `len(prefix) // block_size` block ids are corrupted right after its prefill completes. Recovery is `POST /reset_prefix_cache` (dev mode, lab only) plus the undo log for in-flight state.
6. **The `vllm.general_plugins` entry point stays, but only to check the pin**: its `register()` logs a warning if `vllm.__version__` is not the version in ADR-0002. It does nothing else, because it cannot be relied on to run in workers.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Class-level monkeypatch of `Worker.execute_model` from `register()` | no extra CLI flag | relies on `fork` inheritance; under `spawn` it depends on a second call; patches every process that imports the class |
| `/collective_rpc` from the controller | no plugin server needed | dev mode only; string arguments; goes through the engine core loop; no per-rank control at TP=2 without extra work |
| Forward hooks on attention modules | per-layer precision | run inside captured CUDA graphs, so they do not run on replay |
| Patch the scheduler / `BlockPool` to learn cached blocks | exact cached-block knowledge | runs in the engine core, not the worker (separate process at TP=2); larger surface to keep in sync with vLLM |

## Consequences

- The engine image needs one more flag (`--worker-extension-cls`), added by LC-030 to `deploy/compose` and the k8s manifests.
- Block bookkeeping is duplicated from the scheduler output; it must handle preemption (`preempted_req_ids`) and finished requests, and is unit-tested with recorded `SchedulerOutput` fixtures (LC-030).
- Whether `torch.compile` treats weights as constants is still unknown; LC-031's GPU test (flip → observe drift → restore → checksum via `/weight_checker`) settles it. If weights are constants, `model.weight_bitflip` needs `--enforce-eager` or a recompile, and this ADR is revised.
- Any change of the vLLM pin re-runs the LC-005 checklist before this ADR can be kept.
