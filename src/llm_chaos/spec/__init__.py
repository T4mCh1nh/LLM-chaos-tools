"""Experiment spec ``llmchaos.dev/v1alpha1``: Pydantic models, loader, resolution, JSON Schema.

The contract is README.md in this folder and docs/06-experiment-spec.md.
"""

from llm_chaos.durations import Duration
from llm_chaos.spec.canary import (
    CanarySpec,
    Condition,
    Detector,
    LoadSpec,
    ProbeKind,
    ProbeSetRef,
    Signal,
)
from llm_chaos.spec.checks import SpecIssue, check_experiment
from llm_chaos.spec.loader import (
    SCHEMA_ID,
    InvalidSpecError,
    dump_resolved,
    export_json_schema,
    load_experiment,
    parse_experiment,
)
from llm_chaos.spec.models import (
    API_VERSION,
    Experiment,
    ExperimentSpec,
    FaultStep,
    Metadata,
    RecoverySpec,
    ReportSpec,
    SteadyState,
)
from llm_chaos.spec.targets import Targets

__all__ = [
    "API_VERSION",
    "SCHEMA_ID",
    "CanarySpec",
    "Condition",
    "Detector",
    "Duration",
    "Experiment",
    "ExperimentSpec",
    "FaultStep",
    "InvalidSpecError",
    "LoadSpec",
    "Metadata",
    "ProbeKind",
    "ProbeSetRef",
    "RecoverySpec",
    "ReportSpec",
    "Signal",
    "SpecIssue",
    "SteadyState",
    "Targets",
    "check_experiment",
    "dump_resolved",
    "export_json_schema",
    "load_experiment",
    "parse_experiment",
]
