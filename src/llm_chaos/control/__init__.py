"""Fault Control Protocol (FCP) v0: payloads, the injector-side server and the async client.

The contract is README.md in this folder and docs/03-architecture.md, "Fault Control Protocol".
"""

from llm_chaos.control.app import create_fcp_app
from llm_chaos.control.client import RETRY_STATUSES, FcpClient, panic_sender
from llm_chaos.control.dispatch import Dispatcher, InlineDispatcher, ThreadDispatcher
from llm_chaos.control.schemas import (
    PROBLEM_CONTENT_TYPE,
    Capabilities,
    FaultId,
    FaultRecord,
    Health,
    InjectRequest,
    LeaseRenewal,
    PanicResult,
    Problem,
)
from llm_chaos.control.service import FcpServerConfig, FcpService

__all__ = [
    "PROBLEM_CONTENT_TYPE",
    "RETRY_STATUSES",
    "Capabilities",
    "Dispatcher",
    "FaultId",
    "FaultRecord",
    "FcpClient",
    "FcpServerConfig",
    "FcpService",
    "Health",
    "InjectRequest",
    "InlineDispatcher",
    "LeaseRenewal",
    "PanicResult",
    "Problem",
    "ThreadDispatcher",
    "create_fcp_app",
    "panic_sender",
]
