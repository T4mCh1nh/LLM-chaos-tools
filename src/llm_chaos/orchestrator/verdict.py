"""The verdict of one run (docs/07, "Verdict per run"), from its alerts.

An alert counts when it *fired* after the first injection, until the end of VERIFY (alerts are
only read until then). The window runs past the fault's end on purpose: B2 reads 1 m rates
and lags behind. An alert already firing before the first injection does not count.

``NO_EFFECT``, ``SILENT_MISSED`` and ``FALSE_ALERT`` need the severity of the fault's harm,
which comes with LC-050; until then those runs get no verdict and a note says why.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from llm_chaos.orchestrator.summary import AlertSummary, RunSummary

__all__ = ["NO_ALERT_NOTE", "SILENT_NOTE", "Verdict", "decide"]

Verdict = Literal["ABORTED", "LOUD_DETECTED", "SILENT_DETECTED"]

SILENT_NOTE = "severity not measured: SILENT_DETECTED assumes severity >= S1 (LC-050)"
NO_ALERT_NOTE = "no alert fired: NO_EFFECT vs SILENT_MISSED needs the harm measurement (LC-050)"


def decide(summary: RunSummary) -> tuple[Verdict | None, str | None]:
    """Return the run's verdict and a note when the verdict is missing or assumes something."""
    if summary.outcome == "aborted":
        return "ABORTED", None
    if summary.outcome != "completed":
        return None, f"no verdict for a {summary.outcome.replace('_', ' ')} run"
    injected = [f.injected_at for f in summary.faults if f.injected_at is not None]
    if not injected:
        return None, "no verdict: nothing was injected"
    first = min(injected)
    if _fired_after(summary.classic_alerts, first):
        return "LOUD_DETECTED", None
    if _fired_after(summary.canary_alerts, first):
        return "SILENT_DETECTED", SILENT_NOTE
    return None, NO_ALERT_NOTE


def _fired_after(alerts: list[AlertSummary], first: datetime) -> bool:
    return any(a.fired_at >= first for a in alerts)
