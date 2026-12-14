"""Read-only proof plugin for spike LC-005 (vLLM v0.35.0). Never merged.

- ``register()`` (``vllm.general_plugins``) logs which process it runs in.
- ``ProofExtension`` (``--worker-extension-cls lc005_proof.ProofExtension``) logs where
  ``init_worker_extension`` runs, wraps ``worker.execute_model`` to track request ->
  block ids, and offers ``lc005_probe()`` for ``POST /collective_rpc``.

vLLM internals used, all at v0.35.0:
- vllm/plugins/__init__.py:77-91 (general plugins loader)
- vllm/v1/worker/worker_base.py:418-425 (init_worker_extension after init_device)
- vllm/v1/worker/gpu_worker.py:1523-1594 (Worker.execute_model(scheduler_output))
- vllm/v1/core/sched/output.py:43-80, 141-149 (NewRequestData, CachedRequestData)
- vllm/v1/worker/gpu/model_runner.py:425, 880-891 (model, kv_caches_by_layer)
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import sys
from typing import Any

log = logging.getLogger("lc005")

BLOCKS: dict[str, dict[str, Any]] = {}  # req_id -> {"prompt_len", "blocks", "computed"}


def _where() -> str:
    cuda = "torch not imported"
    if "torch" in sys.modules:
        cuda = f"cuda initialised={sys.modules['torch'].cuda.is_initialized()}"
    return f"pid={os.getpid()} process={multiprocessing.current_process().name} {cuda}"


def register() -> None:
    """General plugin entry point: only log the process it runs in."""
    log.warning("lc005 register() in %s", _where())


def _track(scheduler_output: Any) -> None:
    for req in getattr(scheduler_output, "scheduled_new_reqs", []) or []:
        BLOCKS[req.req_id] = {
            "prompt_len": len(req.prompt_token_ids or []),
            "blocks": list(req.block_ids[0]) if req.block_ids else [],
            "computed": req.num_computed_tokens,
        }
    cached = getattr(scheduler_output, "scheduled_cached_reqs", None)
    if cached is not None:
        for i, req_id in enumerate(cached.req_ids):
            entry = BLOCKS.setdefault(req_id, {"prompt_len": None, "blocks": [], "computed": 0})
            new_ids = cached.new_block_ids[i] if cached.new_block_ids else None
            if new_ids:
                entry["blocks"].extend(new_ids[0])
            entry["computed"] = cached.num_computed_tokens[i]
    # Keep finished requests: the probe wants to see the blocks of the last request.


class ProofExtension:
    """Mixed into vLLM's Worker class by --worker-extension-cls."""

    def init_worker_extension(self) -> None:
        """Called once per worker after init_device; wrap this instance's execute_model."""
        worker: Any = self
        log.warning("lc005 init_worker_extension in %s rank=%s", _where(), worker.rank)
        original = worker.execute_model

        def execute_model(scheduler_output: Any, *args: Any, **kwargs: Any) -> Any:
            _track(scheduler_output)
            return original(scheduler_output, *args, **kwargs)

        worker.execute_model = execute_model
        self._lc005_kv_ids: dict[str, int] = {}

    def lc005_probe(self) -> dict[str, Any]:
        """Return one weight element, one KV element and the tracked block ids (read-only)."""
        worker: Any = self
        runner = worker.model_runner
        model = runner.model
        names = [n for n, _ in model.named_parameters()]
        wname, w = next(
            (n, p) for n, p in model.named_parameters() if n.endswith("qkv_proj.weight")
        )
        kv_by_layer = runner.kv_caches_by_layer
        lname = next(iter(kv_by_layer))
        kv = kv_by_layer[lname]
        replaced = {
            n: self._lc005_kv_ids.get(n) not in (None, id(t)) for n, t in kv_by_layer.items()
        }
        self._lc005_kv_ids = {n: id(t) for n, t in kv_by_layer.items()}
        # Block 1: block 0 is the null block and is never written.
        kv_elem = kv[1, 0, 0, 0].float().item()
        return {
            "where": _where(),
            "rank": worker.rank,
            "num_params": len(names),
            "first_params": names[:5],
            "weight": {
                "name": wname,
                "shape": list(w.shape),
                "dtype": str(w.dtype),
                "data_ptr": w.data_ptr(),
                "element[0,0]": w[0, 0].float().item(),
            },
            "kv": {
                "layers": len(kv_by_layer),
                "layer": lname,
                "shape": list(kv.shape),
                "stride": list(kv.stride()),
                "dtype": str(kv.dtype),
                "data_ptr": kv.data_ptr(),
                "element[1,0,0,0]": kv_elem,
                "views_replaced_since_last_probe": any(replaced.values()),
            },
            "blocks": BLOCKS,
        }
