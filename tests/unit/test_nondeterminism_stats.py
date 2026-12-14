"""Tests for the LC-006 analysis helpers (benchmarks/analysis/nondeterminism_stats.py)."""

from __future__ import annotations

import math

import pytest

import nondeterminism_stats as ns


def _chat(text: str, gen: list[tuple[float, float]], prompt: list[float]) -> dict[str, object]:
    """A minimal vLLM chat response with logprobs, top_logprobs=2 and prompt_logprobs."""
    content = [
        {"token": "t", "logprob": top1, "top_logprobs": [{"logprob": top2}, {"logprob": top1}]}
        for top1, top2 in gen
    ]
    plp: list[object] = [None] + [{"11": {"logprob": lp, "rank": 1}} for lp in prompt]
    return {
        "choices": [{"message": {"content": text}, "logprobs": {"content": content}}],
        "prompt_logprobs": plp,
    }


def test_make_prompts_is_seeded_and_balanced() -> None:
    a, b = ns.make_prompts(100, seed=3), ns.make_prompts(100, seed=3)
    assert a == b
    assert ns.make_prompts(100, seed=4) != a
    assert len({p.id for p in a}) == 100
    for kind in ns.KINDS:
        assert sum(p.kind == kind for p in a) == 25


def test_parse_chat_response_reads_logprobs_margins_and_prompt_logprobs() -> None:
    rec = ns.parse_chat_response(
        "p1", "idle", 0, _chat("391", [(-0.1, -3.1), (-0.5, -0.7)], [-2.0, -4.0])
    )
    assert rec.text == "391"
    assert rec.gen_logprobs == [-0.1, -0.5]
    assert rec.gen_margins == pytest.approx([3.0, 0.2])
    assert rec.prompt_logprobs == [-2.0, -4.0]
    assert ns.Record.from_json(rec.to_json()) == rec


def test_parse_chat_response_tolerates_missing_logprobs() -> None:
    body = {"choices": [{"message": {"content": None}}]}
    rec = ns.parse_chat_response("p1", "idle", 0, body)
    assert (rec.text, rec.gen_logprobs, rec.prompt_logprobs) == ("", [], [])


def _records() -> list[ns.Record]:
    recs = []
    for rep in range(3):
        # p-stable never changes; its prompt logprobs move by 0.01 under load.
        shift = 0.01 if rep else 0.0
        recs.append(ns.Record("p-stable", "idle", rep, "A", [-0.1], [4.0], [-1.0, -2.0]))
        recs.append(
            ns.Record("p-stable", "high", rep, "A", [-0.1 - shift], [4.0], [-1.0 - shift, -2.0])
        )
        # p-tied flips under high load at rep 2.
        recs.append(ns.Record("p-tied", "idle", rep, "B", [-0.7], [0.05], [-3.0]))
        recs.append(
            ns.Record("p-tied", "high", rep, "C" if rep == 2 else "B", [-0.7], [0.05], [-3.0])
        )
    return recs


def test_analyze_counts_changes_against_the_idle_reference() -> None:
    s = ns.analyze(_records())
    assert list(s["levels"]) == ["idle", "high"]
    idle, high = s["levels"]["idle"], s["levels"]["high"]
    assert idle["outputs_compared"] == 4  # reps 1 and 2 of two prompts
    assert idle["output_change_rate"] == 0
    assert high["outputs_compared"] == 6
    assert high["output_change_rate"] == pytest.approx(1 / 6)
    assert high["prompts_changed"] == 1
    assert high["prompt_change_rate"] == pytest.approx(0.5)
    assert high["prompt_logprob_abs_delta"]["max"] == pytest.approx(0.01)
    assert s["prompts_changed_any_level"] == ["p-tied"]
    assert s["min_margin_changed"]["max"] == pytest.approx(0.05)
    assert s["min_margin_stable"]["p50"] == pytest.approx(4.0)


def test_recommendation_scales_the_observed_extremes() -> None:
    s = ns.analyze(_records())
    rec = s["recommendation"]
    assert rec["min_margin"] == pytest.approx(0.075)
    worst_p999 = max(lv["prompt_logprob_abs_delta"]["p999"] for lv in s["levels"].values())
    assert rec["logprob_abs_delta_threshold"] == pytest.approx(2 * worst_p999)


def test_recommendation_falls_back_when_nothing_changed() -> None:
    recs = [r for r in _records() if r.prompt_id == "p-stable"]
    s = ns.analyze(recs)
    assert s["prompts_changed_any_level"] == []
    assert math.isnan(s["min_margin_changed"]["max"])
    assert s["recommendation"]["min_margin"] == 0.5


def test_render_markdown_has_one_row_per_level() -> None:
    s = ns.analyze(_records())
    md = ns.render_markdown(s, {"model": "m", "load_tokens_per_s": {"high": 1234.0}})
    assert "| idle |" in md
    assert "| high |" in md
    assert "1234" in md
    assert "minMargin" in md
