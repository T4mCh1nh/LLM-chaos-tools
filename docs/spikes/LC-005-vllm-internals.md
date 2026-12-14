# Spike LC-005: vLLM internals for injection

- Card: [LC-005](../09-backlog.md#lc-005-spike-vllm-internals-for-injection) · Owner: R2 · Started: 2026-12-14 · Time box: 4 days
- Environment: `vllm/vllm-openai:v0.35.0` (commit `4cc0dd4`), `Qwen/Qwen2.5-1.5B-Instruct` bf16, TP=1, default flags (`vllm serve`, CUDA graphs on, prefix caching on)
- Status: **source reading done, proof run pending.** Every claim below was read in the tagged source on 2026-12-14. The proof plugin (branch `spike/LC-005-proof-plugin`, never merged) still has to run on GPU box A; its outputs go in [Proof results](#proof-results).
- Decision record: [ADR-0006](../adr/0006-engine-plugin-hook.md)

All paths are relative to `https://github.com/vllm-project/vllm/tree/v0.35.0`. Two surprises compared with older vLLM releases shape everything below:

1. The GPU model runner moved to `vllm/v1/worker/gpu/model_runner.py`. The old `gpu_model_runner.py`, `gpu_input_batch.py` and `block_table.py` under `vllm/v1/worker/` no longer exist.
2. **Qwen2 runs on the Transformers modeling backend**: the registry maps `Qwen2ForCausalLM` to `("transformers", "TransformersForCausalLM")` (`vllm/model_executor/models/registry.py:820`). There is no `qwen2.py` model file.

## Questions

1. Which process does `register()` run in, and how does a plugin detect a worker process and its rank?
2. Where are the weights and the KV cache tensors (attribute path, shape, dtype, layout)?
3. How do we map a request to its KV block ids at a safe point, and identify prefix-cache blocks?
4. Where is the per-step hook point, and how does it behave with CUDA graphs?
5. Which dev-mode endpoints exist?

## Q1: processes, `register()` and the worker

| Finding | Evidence |
|---|---|
| `vllm.general_plugins` entry points are loaded by `load_general_plugins()`, which calls each `register()` **at most once per process** (global `plugins_loaded` guard) | `vllm/plugins/__init__.py:18`, `:33`, `:36-74`, `:77-91` |
| It is called in the API server (`EngineArgs.__post_init__`, CLI parsing), in `EngineCore.__init__`, in each worker before the Worker class is built (`WorkerWrapperBase.init_worker`), and in the model-inspection subprocess | `vllm/engine/arg_utils.py:931`, `:3322`; `vllm/v1/engine/core.py:152`; `vllm/v1/worker/worker_base.py:340`; `vllm/model_executor/models/registry.py:1742` |
| Child processes are started with `fork` by default (switched to `spawn` when CUDA is already initialised, under WSL, and in a few other cases). Under `fork` a child inherits `plugins_loaded=True`, so **`register()` does not run again** in the engine core or the workers: only its side effects (module patches) are inherited | `vllm/envs.py:68`, `:955-956`; `vllm/utils/system_utils.py:127-167`, `:196-211`; `vllm/v1/engine/utils.py:278` |
| `vllm serve` with DP=1: one API server process, which starts one `EngineCore` process | `vllm/entrypoints/cli/serve.py:125-126`, `:154-157`; `vllm/v1/engine/utils.py:304-310`, `:352` |
| Executor: `distributed_executor_backend` defaults to `uni` for world size 1 and `mp` for world size > 1 on one node | `vllm/config/parallel.py:438-440`, `:1285-1330`; `vllm/v1/executor/abstract.py:83-90` |
| **TP=1: the worker lives inside the EngineCore process** (`UniProcExecutor` builds `WorkerWrapperBase(rpc_rank=0)` and calls `init_worker`, `init_device`, `load_model` in-process) | `vllm/v1/executor/uniproc_executor.py:54-74` |
| TP=2: `MultiprocExecutor` starts one process per rank, named `VllmWorker-{rank}` (process title `Worker_TP{n}`) | `vllm/v1/executor/multiproc_executor.py:229-244`, `:848-891`, `:1240-1274` |
| Rank inside a worker: `self.rank`, `self.local_rank`, `self.parallel_config.rank`; after `init_device`, `get_tensor_model_parallel_rank()` | `vllm/v1/worker/worker_base.py:93-96`; `vllm/distributed/parallel_state.py:2543-2555` |
| **Supported extension point**: `--worker-extension-cls` (`ParallelConfig.worker_extension_cls`) is mixed into the Worker class; its optional `init_worker_extension(worker)` runs right after `init_device`, and `destroy_worker_extension` on shutdown | `vllm/engine/arg_utils.py:777`, `:1385`; `vllm/config/parallel.py:457`; `vllm/v1/worker/worker_base.py:305-313`, `:360-388`, `:418-425` |

**Answer.** A `register()` cannot tell reliably whether it runs in a worker: at TP=1 the worker is the engine core process, and under `fork` the function does not run in the children at all. The worker extension class is the reliable hook: its `init_worker_extension(worker)` runs exactly once in every process that owns a GPU worker, with the rank and the device already set up. See ADR-0006.

## Q2: weights

| Finding | Evidence |
|---|---|
| Path: `worker.model_runner.model` (the runner is `GPUModelRunner` in `vllm/v1/worker/gpu/model_runner.py`); also `worker.get_model()` | `vllm/v1/worker/gpu_worker.py:636`, `:641-649`, `:1351-1352`; `vllm/v1/worker/gpu/model_runner.py:209`, `:425`, `:622-623` |
| From the executor: `executor.driver_worker.worker` (TP=1); `WorkerProc.worker` (TP=2) | `vllm/v1/worker/worker_base.py:403`, `:427-428`; `vllm/v1/executor/multiproc_executor.py:807` |
| Qwen2 is built by the Transformers backend: `AutoModel.from_config(...)` in the model dtype, then fusers **replace** `q_proj`/`k_proj`/`v_proj` by one `qkv_proj` (`QKVParallelLinear`) and `gate_proj`/`up_proj` by `gate_up_proj` | `vllm/model_executor/models/transformers/base.py:252`, `:334-344`, `:640-650`; `.../transformers/fusers/qkv.py:44`, `:176-208`; `.../fusers/glu.py:70` |
| Expected parameter names (the proof prints the real list): `model.layers.{i}.self_attn.qkv_proj.weight` and `.bias`, `...o_proj.weight`, `model.layers.{i}.mlp.gate_up_proj.weight`, `...down_proj.weight`; `lm_head` is tied to the embedding when the config says so | `.../transformers/causal.py:338-348` |
| dtype `auto` is bf16 for a bf16 checkpoint; modules that Transformers keeps in fp32 stay fp32 | `vllm/config/model.py:218-227`; `.../transformers/base.py:282` |

Under TP each rank holds its own shard (`QKVParallelLinear`, row-parallel `o_proj`), so a weight fault on rank r changes only that shard.

## Q3: KV cache tensors

| Finding | Evidence |
|---|---|
| Allocation: `Worker.initialize_from_config` → `GPUModelRunner.initialize_kv_cache` → `init_kv_cache` → `allocate_kv_cache`, which allocates **one int8 backing buffer** and creates a strided per-layer view on it | `vllm/v1/worker/gpu_worker.py:958-1035`; `vllm/v1/worker/gpu/model_runner.py:691-900`; `vllm/v1/worker/gpu/attn_utils.py:397-432`; `vllm/v1/worker/utils.py:596-678`; `vllm/v1/kv_cache_interface.py:359-418` |
| Binding: each attention layer gets its view as `layer.kv_cache` through `bind_kv_cache`; the layers are in `compilation_config.static_forward_context` | `vllm/v1/worker/gpu/attn_utils.py:435-450`; `vllm/v1/worker/utils.py:949-959`; `vllm/model_executor/layers/attention_layer_base.py:29-35`; `vllm/v1/worker/gpu/model_runner.py:868-869` |
| Runner attributes: `model_runner.kv_caches` (list) and **`model_runner.kv_caches_by_layer`** (dict: layer name → view) | `vllm/v1/worker/gpu/model_runner.py:880-891` |
| **Extensible KV cache is on by default on CUDA**: it reserves address space and commits blocks later; `extend_kv_cache` rebuilds the views at the same addresses and reassigns both attributes. Read the view at use time, never cache it at start-up; touch only block ids the scheduler has assigned | `vllm/config/cache.py:391-397`; `vllm/v1/worker/extensible_kv_cache.py:77-87`, `:190-194`, `:499-592` |
| Default attention backend on Ampere, Ada and Hopper: FLASH_ATTN (FlashInfer first on SM10x) | `vllm/platforms/cuda.py:152-178` |
| Logical view per layer: `(num_blocks, num_kv_heads, block_size, 2 * head_size)` in the KV dtype. FlashAttention splits the last dimension: **K is `[..., :head_size]` and V is `[..., head_size:]`** | `vllm/v1/kv_cache_interface.py:300-316`, `:494-505`; `vllm/v1/attention/backends/flash_attn.py:1358-1359` |
| Physical layout: default preference `LBNHC`, i.e. each layer contiguous, memory order `[block, token, head, K|V]` (override: `VLLM_KV_CACHE_LAYOUT`) | `vllm/v1/attention/backends/utils.py:230-237`, `:409-427`; `vllm/v1/kv_cache_layout.py:23-35`; `vllm/v1/attention/backend.py:392-395` |
| Block size **64** (`DEFAULT_BLOCK_SIZE`; FlashAttention accepts multiples of 16 and keeps the default) | `vllm/config/cache.py:185`, `:486-487`; `vllm/v1/attention/backends/flash_attn.py:455-463` |
| KV dtype `auto` = model dtype (bf16 here) | `vllm/config/cache.py:249-250` |
| Uniform models have one KV cache group; layers of one `KVCacheTensor` share the allocation at `offset + layer * layer_stride + block * block_stride` | `vllm/v1/kv_cache_interface.py:629-648`, `:843-850` |
| Block 0 is the **null block**: never write to it | `vllm/v1/core/block_pool.py:164-165` |

So one KV element is `kv_caches_by_layer[name][block, head, slot, d]`, with `d < head_size` for K and `d ≥ head_size` for V. The proof prints one element and the view's shape, stride and dtype.

## Q4: request → block ids, and the prefix cache

| Finding | Evidence |
|---|---|
| Each step the worker receives a `SchedulerOutput` with `scheduled_new_reqs` (`NewRequestData`: `req_id`, **`prompt_token_ids`**, `block_ids` as one list per KV group, `num_computed_tokens`, `prefill_token_ids`), `scheduled_cached_reqs` (`req_ids`, `new_block_ids` to append, `num_computed_tokens`), `num_scheduled_tokens` and `finished_req_ids` | `vllm/v1/core/sched/output.py:43-80`, `:141-149`, `:245-329` |
| The runner copies block ids into GPU-side block tables (`StagedWriteTensor`); there is no convenient CPU list to read later | `vllm/v1/worker/gpu/model_runner.py:1315-1410`; `vllm/v1/worker/gpu/states.py:28`, `:101`; `vllm/v1/worker/gpu/block_table.py:80-86`, `:138-157` |
| Prefix caching lives in the scheduler: `KVCacheManager` (`get_computed_blocks`, `allocate_slots`, `cache_blocks`, `reset_prefix_cache`) and `BlockPool` (`cached_block_hash_to_block`, `cache_full_blocks`); the default hash is sha256 | `vllm/v1/core/kv_cache_manager.py:132`, `:315`, `:428`, `:747`, `:847`; `vllm/v1/core/block_pool.py:107`, `:156`, `:203`; `vllm/config/cache.py:271-273` |
| Block hashes chain through the parent block; **`cache_salt` is an extra key of the first block only**, so it salts the whole chain | `vllm/v1/core/kv_cache_utils.py:699-703`, `:747-777` |
| Workers are not told which blocks are cached, nor when a cached block is evicted | (no such field in `SchedulerOutput`, `output.py:245-329`) |

**Approach (inferred from the code above, to be confirmed by the proof).** The plugin tracks block ids itself from each `SchedulerOutput` (new requests: `block_ids[0]`; running requests: append `new_block_ids[0]`; drop `finished_req_ids`). For `model.prefix_cache_corrupt`, a target request is one whose `prompt_token_ids` start with the target prefix tokens. Once its `num_computed_tokens` reaches the prefix length in a later step, the first `len(prefix) // 64` entries of its `block_ids[0]` are full blocks that the scheduler has cached, and later requests with the same prefix and no salt reuse them. A probe with a fresh `cache_salt` hashes differently, so it never reuses a poisoned block: that is exactly the A/B difference C-03 measures. If a target block has been evicted and reused in between, the fault hits another request instead; the executor should therefore corrupt right after the prefill completes and record the block ids in the undo log.

## Q5: per-step hook point and CUDA graphs

| Finding | Evidence |
|---|---|
| Per step, the executor calls `Worker.execute_model(scheduler_output)`, which calls `model_runner.execute_model`; sampling is a separate `Worker.sample_tokens` call | `vllm/v1/worker/gpu_worker.py:1515-1594`; `vllm/v1/worker/worker_base.py:440-445`; `vllm/v1/engine/core.py:710-728` |
| The runner applies the request updates and block-table writes at the start of `execute_model` | `vllm/v1/worker/gpu/model_runner.py:1865-1888` |
| **Async scheduling is on by default** (depth 2): the next step can be scheduled before the previous one is sampled | `vllm/config/scheduler.py:275`, `:280`; `vllm/config/vllm.py:1813-1840`; `vllm/v1/executor/uniproc_executor.py:157-158` |
| The runner works on the current CUDA stream | `vllm/v1/worker/gpu/model_runner.py:668-670` |
| CUDA graph mode defaults to `FULL_AND_PIECEWISE` (optimisation level O2) | `vllm/config/vllm.py:347-361`, `:536`; `vllm/config/compilation.py:750-775` |
| Graphs record tensor addresses: full graphs are replayed as captured, and the piecewise wrapper asserts that input `data_ptr()`s match on replay | `vllm/v1/worker/gpu/cudagraph_utils.py:519-541`, `:599-612`; `vllm/compilation/cuda_graph.py:144`, `:277-280`, `:310`, `:345-351` |
| Engine-side utility calls (`collective_rpc`) are handled in the engine core loop, between `_process_input_queue` and `_process_engine_step` | `vllm/v1/engine/core.py:1860-1871`, `:2036-2060`, `:1279-1286` |

**Answer.** The safe point is a wrapper around the worker's `execute_model`: drain the fault queue, then call the original. Writes go in place (`tensor[idx] = value` on the existing storage, on the current stream), so they are ordered before the forward pass that follows and stay visible to replayed CUDA graphs, which hold the same addresses. Never reallocate a tensor. With async scheduling the previous step may still be running on the GPU when the wrapper runs; because the write is queued on the same stream it executes after that step's kernels (inference from stream ordering, confirmed by the proof if the printed element changes only for later requests).

**Unknown:** whether `torch.compile` captures weights as constants instead of inputs. If it did, an in-place weight flip would not change the output. The proof checks it directly (flip, observe C-02 drift, restore).

## Q6: dev-mode endpoints (`VLLM_SERVER_DEV_MODE=1`)

Registered by `vllm/entrypoints/launchers/api_server/routers.py:46-53` (`vllm/entrypoints/serve/__init__.py:43-65`); the variable is defined at `vllm/envs.py:1578`.

| Route | Use for us | Evidence |
|---|---|---|
| `POST /reset_prefix_cache?reset_running_requests=&reset_external=` | recovery of `model.prefix_cache_corrupt` (LC-033) | `vllm/entrypoints/serve/dev/cache/api_router.py:20-44` |
| `POST /reset_mm_cache`, `POST /reset_encoder_cache` | none | same file, `:47`, `:57` |
| `POST /collective_rpc` with `{method, args: [str], kwargs: {str: str}, timeout}` | runs a worker method by name; used by the proof, **not** by the product (dev only, string arguments) | `vllm/entrypoints/serve/dev/rpc/api_router.py:23-59` |
| `GET /server_info?config_format=text\|json` | record the resolved config (backend, block size, cudagraph mode) in run directories | `vllm/entrypoints/serve/dev/server_info/api_router.py:43-46` |
| `POST /sleep`, `POST /release_kv_cache_memory`, `POST /wake_up`, `GET /is_sleeping` | none | `vllm/entrypoints/serve/dev/sleep/api_router.py:26-62` |
| RL routes, among them `POST /weight_checker` with `{action: checksum\|reset\|compare, baseline}` calling the worker's weight checksums | **bit-exact restore check** for `model.weight_bitflip` (LC-031) | `vllm/entrypoints/rl/online/api_router.py:240-250`; `vllm/v1/worker/gpu_worker.py:446-452` |

Dev mode exposes all of these to anyone who reaches port 8000, which is one more reason the lab stack binds to `127.0.0.1` (LC-004).

## Proof plugin

Branch `spike/LC-005-proof-plugin` (local, **never merged**) adds `spikes/lc005_proof/`, a throwaway package with:

- a `vllm.general_plugins` entry point whose `register()` logs the process id, process name and whether CUDA is initialised, to show where it runs (expected: API server only, under `fork`);
- `ProofExtension`, loaded with `--worker-extension-cls lc005_proof.ProofExtension`, whose `init_worker_extension` logs the rank and wraps `worker.execute_model` to track request → block ids;
- `lc005_probe()`, called through `POST /collective_rpc`, which returns one weight element and one KV element (with names, shapes, strides, dtypes, `data_ptr`s), the first parameter names, the tracked block ids, and whether the KV view object changed since start-up.

Run it on GPU box A (the image is not modified; the package is installed at container start):

```bash
git switch spike/LC-005-proof-plugin
docker run --rm --name lc005 --gpus all --ipc=host -p 127.0.0.1:8001:8000 \
  -e VLLM_SERVER_DEV_MODE=1 -v "$PWD/spikes/lc005_proof:/lc005:ro" \
  -v hf-cache:/root/.cache/huggingface --entrypoint bash vllm/vllm-openai:v0.35.0 -c \
  'pip install --no-deps /lc005 && vllm serve Qwen/Qwen2.5-1.5B-Instruct \
     --worker-extension-cls lc005_proof.ProofExtension --seed 0' 2>&1 | tee runs/lc005.log
# in a second shell, once the server listens:
python3 -c 'import json; print(json.dumps({"model": "Qwen/Qwen2.5-1.5B-Instruct", "max_tokens": 4,
  "prompt": open("canary-sets/hot-prefixes/support-bot.txt").read()}))' \
  | curl -s localhost:8001/v1/completions -H 'Content-Type: application/json' -d @- >/dev/null
curl -s localhost:8001/collective_rpc -H 'Content-Type: application/json' \
  -d '{"method":"lc005_probe"}' | python3 -m json.tool | tee runs/lc005-probe.json
curl -s 'localhost:8001/server_info?config_format=json' > runs/lc005-server-info.json
grep -E 'lc005|attention backend|block_size|cudagraph' runs/lc005.log | head -40
```

## Proof results

To be filled in from the run on GPU box A.

| Item | Value |
|---|---|
| Processes where `register()` logged (name, pid) | TBD |
| Process and rank where `init_worker_extension` ran | TBD |
| First 5 parameter names, and the dtype and shape of `qkv_proj.weight` of layer 0 | TBD |
| Weight element printed (name, index, value) | TBD |
| KV view: layer name, shape, stride, dtype, number of blocks | TBD |
| KV element printed (layer, block, head, slot, d, value) | TBD |
| Block ids tracked for the hot-prefix request, `num_computed_tokens` | TBD |
| Attention backend, block size and cudagraph mode from `/server_info` | TBD |
| KV view object replaced after start-up (extensible cache)? | TBD |

## Recommendation

- Write ADR-0006 (done, status *Proposed* until the proof results are in): worker extension class + instance-level `execute_model` wrapper + one FCP server per worker.
- LC-030 builds the real plugin on that design. LC-031 uses `/weight_checker` checksums for the bit-exact restore test. LC-032 and LC-033 read `kv_caches_by_layer` at use time and track block ids from `SchedulerOutput`. LC-033 recovers with `/reset_prefix_cache`.
- Re-run this checklist whenever the vLLM pin changes (ADR-0002 upgrade procedure): several of these internals moved between recent releases.

## Open issues

- Real parameter names of Qwen2 under the Transformers backend (the GLU fuser depends on detecting the data flow); the proof prints them.
- Whether any Qwen2 module stays fp32 (`keep_in_fp32`).
- Whether `torch.compile` turns weights into constants (see Q5).
- Behaviour of `/collective_rpc` with async scheduling under load: the proof runs at idle only.
