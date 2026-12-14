"""Pure helpers for spike LC-006: probe prompts, response parsing and statistics.

No network and no GPU here, so the unit tests can cover all of it
(``tests/unit/test_nondeterminism_stats.py``). The collector that talks to vLLM is
``nondeterminism.py`` next to this file.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

#: Prompt kinds, 25 prompts each. Arithmetic and sorting have one right answer (like the
#: golden set); the open kinds have many near-tied continuations, which is where
#: temperature-0 outputs flip first.
KINDS = ("arithmetic", "sorting", "fact", "open")

_WORDS = (
    "apple",
    "river",
    "candle",
    "violet",
    "harbor",
    "pencil",
    "meadow",
    "copper",
    "lantern",
    "orbit",
    "saddle",
    "thunder",
    "walnut",
    "glacier",
    "marble",
    "falcon",
)
_COUNTRIES = (
    "France",
    "Japan",
    "Brazil",
    "Kenya",
    "Canada",
    "Vietnam",
    "Egypt",
    "Norway",
    "Mexico",
    "India",
    "Spain",
    "Chile",
    "Ghana",
    "Peru",
    "Poland",
    "Thailand",
)
_TOPICS = (
    "a lighthouse keeper",
    "the smell of rain",
    "a broken clock",
    "an old map",
    "the first snow",
    "a quiet library",
    "a night train",
    "a forgotten garden",
    "a paper boat",
    "the last bus home",
    "a street market",
    "a mountain village",
)


@dataclass(frozen=True)
class Probe:
    """One probe prompt sent at temperature 0."""

    id: str
    kind: str
    content: str
    max_tokens: int


def make_prompts(n: int = 100, seed: int = 0) -> list[Probe]:
    """Build ``n`` probe prompts, an equal share of each kind, from a seeded generator."""
    rng = np.random.default_rng(seed)
    probes: list[Probe] = []
    for i in range(n):
        kind = KINDS[i % len(KINDS)]
        if kind == "arithmetic":
            a, b = (int(x) for x in rng.integers(12, 999, size=2))
            text, max_tokens = f"Compute {a} * {b}. Reply with the number only.", 12
        elif kind == "sorting":
            words = [str(w) for w in rng.choice(_WORDS, size=5, replace=False)]
            text = (
                "Sort these words alphabetically and reply with them separated by single "
                f"spaces, nothing else: {' '.join(words)}"
            )
            max_tokens = 24
        elif kind == "fact":
            country = str(rng.choice(_COUNTRIES))
            text, max_tokens = f"Name the capital of {country} and one fact about it.", 48
        else:
            topic = str(rng.choice(_TOPICS))
            text, max_tokens = f"Write two sentences about {topic}.", 64
        probes.append(Probe(id=f"{kind}-{i:03d}", kind=kind, content=text, max_tokens=max_tokens))
    return probes


@dataclass
class Record:
    """What one probe request returned (one line of ``records.jsonl``)."""

    prompt_id: str
    level: str
    rep: int
    text: str
    gen_logprobs: list[float] = field(default_factory=list)
    #: top-1 minus top-2 logprob for each generated token
    gen_margins: list[float] = field(default_factory=list)
    prompt_logprobs: list[float] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        """Return the record as a JSON-ready dict."""
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Record:
        """Rebuild a record from :meth:`to_json` output."""
        return cls(**d)


def parse_chat_response(prompt_id: str, level: str, rep: int, body: dict[str, Any]) -> Record:
    """Turn a vLLM ``/v1/chat/completions`` response into a :class:`Record`.

    The request asks for ``logprobs=true, top_logprobs=2, prompt_logprobs=0``. With
    ``prompt_logprobs=0`` vLLM returns, for each prompt position after the first, a
    dict holding only the actual token; if it holds more, the first entry is the
    actual token (vLLM builds the dict with it first).
    """
    choice = body["choices"][0]
    text = choice["message"]["content"] or ""
    gen_lp: list[float] = []
    margins: list[float] = []
    for tok in (choice.get("logprobs") or {}).get("content") or []:
        gen_lp.append(float(tok["logprob"]))
        tops = sorted((float(t["logprob"]) for t in tok.get("top_logprobs") or []), reverse=True)
        if len(tops) >= 2:
            margins.append(tops[0] - tops[1])
    prompt_lp: list[float] = []
    for pos in body.get("prompt_logprobs") or []:
        if pos:
            first = next(iter(pos.values()))
            prompt_lp.append(float(first["logprob"]))
    return Record(prompt_id, level, rep, text, gen_lp, margins, prompt_lp)


def _pct(values: list[float], q: float) -> float:
    return float(np.percentile(values, q)) if values else math.nan


def _dist(values: list[float]) -> dict[str, float]:
    return {
        "n": float(len(values)),
        "mean": float(np.mean(values)) if values else math.nan,
        "p50": _pct(values, 50),
        "p99": _pct(values, 99),
        "p999": _pct(values, 99.9),
        "max": max(values) if values else math.nan,
    }


def analyze(records: list[Record], reference_level: str = "idle") -> dict[str, Any]:
    """Compare every record with the reference (``reference_level``, repetition 0).

    Returns per-level statistics: the share of prompts whose output ever differs from
    the reference, the share of outputs that differ, the distribution of absolute
    per-token prompt-logprob deltas, the generated-token logprob deltas of outputs that
    did not change, and the smallest top-1/top-2 margin of the changed prompts.
    """
    by_prompt: dict[str, list[Record]] = defaultdict(list)
    for r in records:
        by_prompt[r.prompt_id].append(r)
    levels = sorted({r.level for r in records}, key=lambda lv: (lv != reference_level, lv))

    ref: dict[str, Record] = {}
    for pid, rs in by_prompt.items():
        cands = [r for r in rs if r.level == reference_level] or rs
        ref[pid] = min(cands, key=lambda r: r.rep)

    out: dict[str, Any] = {"reference": reference_level, "prompts": len(by_prompt), "levels": {}}
    changed_any: set[str] = set()
    for lv in levels:
        changed: set[str] = set()
        outputs = diff_outputs = 0
        prompt_d: list[float] = []
        gen_d: list[float] = []
        for pid, rs in by_prompt.items():
            base = ref[pid]
            for r in rs:
                if r.level != lv or r is base:
                    continue
                outputs += 1
                n = min(len(r.prompt_logprobs), len(base.prompt_logprobs))
                prompt_d += [
                    abs(a - b)
                    for a, b in zip(r.prompt_logprobs[:n], base.prompt_logprobs[:n], strict=True)
                ]
                if r.text != base.text:
                    diff_outputs += 1
                    changed.add(pid)
                else:
                    m = min(len(r.gen_logprobs), len(base.gen_logprobs))
                    gen_d += [
                        abs(a - b)
                        for a, b in zip(r.gen_logprobs[:m], base.gen_logprobs[:m], strict=True)
                    ]
        changed_any |= changed
        out["levels"][lv] = {
            "outputs_compared": outputs,
            "output_change_rate": diff_outputs / outputs if outputs else math.nan,
            "prompts_changed": len(changed),
            "prompt_change_rate": len(changed) / len(by_prompt) if by_prompt else math.nan,
            "prompt_logprob_abs_delta": _dist(prompt_d),
            "gen_logprob_abs_delta_same_output": _dist(gen_d),
        }

    min_margin = {pid: min(ref[pid].gen_margins, default=math.inf) for pid in by_prompt}
    changed_margins = [min_margin[p] for p in changed_any]
    stable_margins = [min_margin[p] for p in by_prompt if p not in changed_any]
    out["prompts_changed_any_level"] = sorted(changed_any)
    out["min_margin_changed"] = _dist([m for m in changed_margins if math.isfinite(m)])
    out["min_margin_stable"] = _dist([m for m in stable_margins if math.isfinite(m)])
    out["recommendation"] = recommend(out)
    return out


def recommend(summary: dict[str, Any]) -> dict[str, float]:
    """Derive starting tolerances from :func:`analyze` output.

    - ``logprob_abs_delta_threshold``: twice the worst p99.9 prompt-logprob delta over
      all load levels, so that normal nondeterminism stays well below the C-02 alert.
    - ``min_margin``: 1.5 times the largest minimum margin seen on a prompt whose output
      changed. Golden probes need a margin above it (C-01 builder). If no output changed,
      it falls back to 0.5 nats, a conservative default to revisit.
    """
    p999 = [
        lv["prompt_logprob_abs_delta"]["p999"]
        for lv in summary["levels"].values()
        if not math.isnan(lv["prompt_logprob_abs_delta"]["p999"])
    ]
    changed_max = summary["min_margin_changed"]["max"]
    return {
        "logprob_abs_delta_threshold": 2 * max(p999) if p999 else math.nan,
        "min_margin": 1.5 * changed_max if not math.isnan(changed_max) else 0.5,
    }


def render_markdown(summary: dict[str, Any], meta: dict[str, Any]) -> str:
    """Render the tables pasted into ``docs/spikes/LC-006-nondeterminism.md``."""
    lines = [
        f"Model `{meta.get('model', '?')}`, vLLM `{meta.get('vllm_version', '?')}`, "
        f"batch invariant: `{meta.get('batch_invariant', '?')}`, "
        f"cache: `{meta.get('cache', '?')}`, "
        f"{summary['prompts']} prompts, reference `{summary['reference']}` rep 0.",
        "",
        "| Level | Outputs compared | Output change rate | Prompts changed | "
        "Prompt-logprob abs delta p50 / p99 / p99.9 / max | Load tok/s |",
        "|---|---|---|---|---|---|",
    ]
    tput = meta.get("load_tokens_per_s", {})
    for lv, s in summary["levels"].items():
        d = s["prompt_logprob_abs_delta"]
        lines.append(
            f"| {lv} | {s['outputs_compared']} | {s['output_change_rate']:.2%} | "
            f"{s['prompts_changed']} ({s['prompt_change_rate']:.0%}) | "
            f"{d['p50']:.2e} / {d['p99']:.2e} / {d['p999']:.2e} / {d['max']:.2e} | "
            f"{tput.get(lv, float('nan')):.0f} |"
        )
    mc, ms = summary["min_margin_changed"], summary["min_margin_stable"]
    rec = summary["recommendation"]
    lines += [
        "",
        f"Minimum top-1/top-2 margin (nats): changed prompts max {mc['max']:.3f} "
        f"(n={mc['n']:.0f}), stable prompts p50 {ms['p50']:.3f} (n={ms['n']:.0f}).",
        "",
        f"Recommended start: C-02 per-token threshold {rec['logprob_abs_delta_threshold']:.2e}, "
        f"C-01 `minMargin` {rec['min_margin']:.3f}.",
    ]
    return "\n".join(lines) + "\n"
