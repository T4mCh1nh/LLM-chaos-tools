"""The fault timeline of a run: when each fault starts and ends, its FCP id and its seed."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from llm_chaos.control import InjectRequest
from llm_chaos.orchestrator.targets import injector_url
from llm_chaos.spec import Experiment, FaultStep

__all__ = ["PlannedFault", "fault_seed", "observe_end", "plan_faults"]


def fault_seed(spec_seed: int, name: str) -> int:
    """A per-fault seed derived from the spec seed: stable, and different for each fault."""
    digest = hashlib.sha256(f"{spec_seed}/{name}".encode()).digest()
    return int.from_bytes(digest[:8], "big") >> 1  # 63 bits: fits a signed int64


@dataclass(frozen=True)
class PlannedFault:
    """One fault step, resolved for this run.

    Attributes:
        step: The step from the spec.
        fault_id: The FCP id, ``<experiment>/<fault>/<run id>``: unique per run, so a retried
            inject is idempotent and another run never collides with it.
        seed: Seeds the executor's random draws.
        url: The injector's FCP base URL.
        start_s: Seconds after the end of the steady state.
        end_s: When to recover it, or None for an instantaneous fault (recovered at RECOVER).
    """

    step: FaultStep
    fault_id: str
    seed: int
    url: str
    start_s: float
    end_s: float | None

    def request(self, experiment: str) -> InjectRequest:
        """The ``POST /v1/faults`` body."""
        return InjectRequest(
            id=self.fault_id,
            type=self.step.type,
            params=self.step.params,
            ttl=self.step.ttl,
            seed=self.seed,
            experiment=experiment,
        )


def plan_faults(exp: Experiment, run_id: str) -> list[PlannedFault]:
    """Resolve every fault step of ``exp``, in spec order.

    ``exp`` must be resolved (its seed set), as :func:`llm_chaos.spec.load_experiment` does.
    """
    seed = exp.spec.seed
    if seed is None:
        raise ValueError("the experiment has no seed: load it with load_experiment")
    planned = []
    for step in exp.spec.faults:
        start = step.start.total_seconds()
        end = None if step.duration is None else start + step.duration.total_seconds()
        planned.append(
            PlannedFault(
                step=step,
                fault_id=f"{exp.metadata.name}/{step.name}/{run_id}",
                seed=fault_seed(seed, step.name),
                url=injector_url(exp, step.injector),
                start_s=start,
                end_s=end,
            )
        )
    return planned


def observe_end(planned: list[PlannedFault]) -> float:
    """Seconds after the steady state when the last fault ends (or starts, if instantaneous)."""
    return max((p.end_s if p.end_s is not None else p.start_s) for p in planned)
