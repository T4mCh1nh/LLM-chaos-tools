"""The canary metrics match docs/03-architecture.md (LC-019)."""

from __future__ import annotations

import re
from pathlib import Path

from llm_chaos.observability.metrics import CANARY_METRIC_NAMES, CanaryMetrics

DOC = Path(__file__).resolve().parents[3] / "docs" / "03-architecture.md"


def test_declared_names_match_the_doc() -> None:
    documented = set(re.findall(r"^\| `(llmchaos_canary_\w+)` \|", DOC.read_text("utf-8"), re.M))
    assert documented == set(CANARY_METRIC_NAMES)


def test_registry_exposes_every_name_with_its_labels() -> None:
    metrics = CanaryMetrics()
    metrics.probes.labels("s/golden_exact", "golden_exact", "t", "pass").inc()
    metrics.pass_ratio.labels("s/golden_exact", "t").set(1)
    metrics.logprob_drift.labels("s/logprob_fingerprint", "t").set(0)
    metrics.prefix_divergence.labels("support-bot", "t").set(0)
    metrics.alert.labels("golden-pass", "t").set(0)
    metrics.latency.labels("golden_exact").observe(0.1)
    body, content_type = metrics.render()
    text = body.decode()
    assert content_type.startswith("text/plain")
    for name in CANARY_METRIC_NAMES:
        assert f"# TYPE {name} " in text
    assert (
        'llmchaos_canary_probe_total{kind="golden_exact",outcome="pass",'
        'probe_set="s/golden_exact",target="t"} 1.0' in text
    )
