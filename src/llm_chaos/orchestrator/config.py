"""Settings of one orchestrator process."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from llm_chaos.safety import default_audit_path
from llm_chaos.safety.audit import RUNS_DIR_ENV

__all__ = ["OrchestratorConfig"]


@dataclass(frozen=True)
class OrchestratorConfig:
    """Where runs go, how to reach the injectors, and whether to inject at all.

    Attributes:
        runs_dir: Parent of every run directory (``LLMCHAOS_RUNS_DIR``, ``runs`` by default).
        fcp_token: Bearer token of the injectors' FCP servers (``LLMCHAOS_FCP_TOKEN``).
        dry_run: Run PRECHECK and write the planned timeline, but inject nothing.
        base_dir: Relative paths in the spec (probe sets) are read from here.
        audit_path: The shared audit log; None writes no audit records.
    """

    runs_dir: Path = Path("runs")
    fcp_token: str = ""
    dry_run: bool = False
    base_dir: Path = Path()
    audit_path: Path | None = None

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] | None = None, *, dry_run: bool = False
    ) -> OrchestratorConfig:
        """Read ``LLMCHAOS_RUNS_DIR`` and ``LLMCHAOS_FCP_TOKEN``; audit to ``runs/audit.jsonl``."""
        env = os.environ if environ is None else environ
        return cls(
            runs_dir=Path(env.get(RUNS_DIR_ENV) or "runs"),
            fcp_token=env.get("LLMCHAOS_FCP_TOKEN", ""),
            dry_run=dry_run,
            audit_path=default_audit_path(env),
        )
