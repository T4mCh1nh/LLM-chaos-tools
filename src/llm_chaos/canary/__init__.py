"""Canary subsystem: probes, golden sets, comparators, detectors, scheduler and service.

The contract is README.md in this folder and docs/05-canary-detection.md.
"""

from llm_chaos.canary.client import fetch_status
from llm_chaos.canary.errors import (
    CanaryConfigError,
    CanaryError,
    ProbeRequestError,
    ProbeSetError,
)
from llm_chaos.canary.golden import ProbeSet, load_probe_set
from llm_chaos.canary.results import (
    AlertState,
    CanaryStatus,
    Outcome,
    ProbeResult,
    ProbeSetStatus,
)
from llm_chaos.canary.runner import CanaryRunner
from llm_chaos.canary.service import create_canary_app

__all__ = [
    "AlertState",
    "CanaryConfigError",
    "CanaryError",
    "CanaryRunner",
    "CanaryStatus",
    "Outcome",
    "ProbeRequestError",
    "ProbeResult",
    "ProbeSet",
    "ProbeSetError",
    "ProbeSetStatus",
    "create_canary_app",
    "fetch_status",
    "load_probe_set",
]
