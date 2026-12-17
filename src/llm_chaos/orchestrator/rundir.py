"""The run directory: ``runs/<UTC timestamp>_<experiment>/`` (docs/03, "Run directory")."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import IO

from llm_chaos.canary import ProbeResult
from llm_chaos.observability.events import Event, JsonlEventSink
from llm_chaos.orchestrator.summary import RunSummary
from llm_chaos.orchestrator.targets import TargetsFile
from llm_chaos.spec import Experiment, dump_resolved

__all__ = ["RunDirectory", "run_id_for"]


def run_id_for(now: datetime) -> str:
    """``20261217T101500Z``: the run's UTC start, used in the directory and in fault ids."""
    return now.strftime("%Y%m%dT%H%M%SZ")


class RunDirectory:
    """Owns the files of one run. Small appends go through open buffered files.

    Files: ``spec.resolved.yaml``, ``targets.json``, ``events.jsonl``, ``canary.jsonl``,
    ``summary.json``. ``load.jsonl`` (LC-017), ``metrics/*.csv`` and ``report.html`` (LC-045)
    come later.

    Args:
        runs_dir: The parent directory; created if missing.
        experiment: The experiment name.
        run_id: From :func:`run_id_for`. A second run in the same second gets ``-2``, ``-3``…
    """

    def __init__(self, runs_dir: Path, experiment: str, run_id: str) -> None:
        runs_dir.mkdir(parents=True, exist_ok=True)
        path = runs_dir / f"{run_id}_{experiment}"
        n = 1
        while True:
            try:
                path.mkdir()
                break
            except FileExistsError:
                n += 1
                path = runs_dir / f"{run_id}_{experiment}-{n}"
        self.path = path
        self.events = JsonlEventSink(path / "events.jsonl")
        self._canary: IO[str] | None = None

    def emit(self, event: Event) -> None:
        """Append one event to ``events.jsonl``."""
        self.events.emit(event)

    def write_spec(self, exp: Experiment) -> None:
        """``spec.resolved.yaml``: defaults and the seed filled in."""
        (self.path / "spec.resolved.yaml").write_text(dump_resolved(exp), encoding="utf-8")

    def write_targets(self, targets: TargetsFile) -> None:
        """``targets.json``."""
        text = targets.model_dump_json(by_alias=True, indent=2)
        (self.path / "targets.json").write_text(text + "\n", encoding="utf-8")

    def write_probe(self, result: ProbeResult) -> None:
        """Append one probe result to ``canary.jsonl``."""
        if self._canary is None:
            self._canary = (self.path / "canary.jsonl").open("a", encoding="utf-8")
        self._canary.write(result.model_dump_json(by_alias=True) + "\n")

    def write_summary(self, summary: RunSummary) -> None:
        """``summary.json``, rewritten whole."""
        text = summary.model_dump_json(by_alias=True, indent=2)
        (self.path / "summary.json").write_text(text + "\n", encoding="utf-8")

    def close(self) -> None:
        """Close the open files. Idempotent."""
        self.events.close()
        if self._canary is not None:
            self._canary.close()
            self._canary = None
