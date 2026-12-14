"""Safety layer: lab guard, TTL leases (dead-man switch), panic, audit log and state file.

The contract is README.md in this folder. This package imports nothing from the other
llm_chaos packages and no heavy dependency, so every process can use it.
"""

from llm_chaos.safety.audit import (
    AUDIT_SCHEMA_VERSION,
    AuditAction,
    AuditLog,
    AuditRecord,
    AuditResult,
    default_actor,
    default_audit_path,
    read_audit_log,
)
from llm_chaos.safety.clock import Clock, ManualClock, SystemClock
from llm_chaos.safety.errors import (
    AuditLogError,
    GuardRefusedError,
    LeaseError,
    LeaseExpiredError,
    LeaseNotFoundError,
    PanicConfigError,
    RecoveryFailedError,
    SafetyError,
    StateFileError,
)
from llm_chaos.safety.guard import GuardDecision, LabGuard, target_host
from llm_chaos.safety.leases import (
    Lease,
    LeaseManager,
    RecoverCallback,
    RecoveryOutcome,
    RecoveryReason,
    effective_ttl,
    heartbeat_interval,
)
from llm_chaos.safety.panic import (
    InjectorEndpoint,
    InjectorKind,
    PanicOutcome,
    PanicReport,
    PanicSender,
    endpoints_from_env,
    run_panic,
)
from llm_chaos.safety.state_file import StateEntry, StateFile

__all__ = [
    "AUDIT_SCHEMA_VERSION",
    "AuditAction",
    "AuditLog",
    "AuditLogError",
    "AuditRecord",
    "AuditResult",
    "Clock",
    "GuardDecision",
    "GuardRefusedError",
    "InjectorEndpoint",
    "InjectorKind",
    "LabGuard",
    "Lease",
    "LeaseError",
    "LeaseExpiredError",
    "LeaseManager",
    "LeaseNotFoundError",
    "ManualClock",
    "PanicConfigError",
    "PanicOutcome",
    "PanicReport",
    "PanicSender",
    "RecoverCallback",
    "RecoveryFailedError",
    "RecoveryOutcome",
    "RecoveryReason",
    "SafetyError",
    "StateEntry",
    "StateFile",
    "StateFileError",
    "SystemClock",
    "default_actor",
    "default_audit_path",
    "effective_ttl",
    "endpoints_from_env",
    "heartbeat_interval",
    "read_audit_log",
    "run_panic",
    "target_host",
]
