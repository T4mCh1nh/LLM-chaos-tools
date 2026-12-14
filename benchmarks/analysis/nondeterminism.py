"""Spike LC-006: how unstable are temperature-0 outputs and logprobs under load?

A human runs this against the lab vLLM server (docs/spikes/LC-006-nondeterminism.md):

    uv run python benchmarks/analysis/nondeterminism.py collect --out runs/lc-006/default
    uv run python benchmarks/analysis/nondeterminism.py analyze runs/lc-006/default

``collect`` sends the 100 probe prompts ``--reps`` times at each load level while
background workers keep ``concurrency`` requests in flight, so the probes share batches
of different sizes. Every probe uses temperature 0, ``top_logprobs=2`` and
``prompt_logprobs=0``. By default each probe carries a fresh ``cache_salt``, so its
prefill is recomputed instead of read from the prefix cache (``--cache shared`` turns
that off). It sends only ordinary inference requests and refuses a host that is not
localhost or listed in ``LLMCHAOS_ALLOWED_TARGETS``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import numpy as np

from nondeterminism_stats import (
    Probe,
    Record,
    analyze,
    make_prompts,
    parse_chat_response,
    render_markdown,
)

DEFAULT_LEVELS = "idle:0,medium:8,high:32"
Meta = dict[str, Any]


def check_target(url: str) -> None:
    """Exit unless the URL's host is localhost or an allowed lab target."""
    host = urlparse(url).hostname or ""
    allowed = {"localhost", "127.0.0.1"} | {
        h.strip() for h in os.environ.get("LLMCHAOS_ALLOWED_TARGETS", "").split(",") if h.strip()
    }
    if host not in allowed:
        sys.exit(f"refusing {url}: host {host!r} is not localhost or in LLMCHAOS_ALLOWED_TARGETS")


def parse_levels(spec: str) -> list[tuple[str, int]]:
    """Parse ``name:concurrency,...`` into pairs, e.g. ``idle:0,high:32``."""
    levels = []
    for part in spec.split(","):
        name, _, conc = part.partition(":")
        levels.append((name.strip(), int(conc)))
    return levels


class Load:
    """Background traffic: ``concurrency`` workers sending long sampled completions."""

    def __init__(self, client: httpx.AsyncClient, model: str, concurrency: int, seed: int) -> None:
        self.client, self.model, self.concurrency = client, model, concurrency
        self.rng = np.random.default_rng(seed)
        self.tokens = 0
        self.errors = 0
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    async def _worker(self) -> None:
        while not self._stop.is_set():
            n = int(self.rng.integers(200, 800))
            body = {
                "model": self.model,
                "messages": [{"role": "user", "content": f"Tell a long story about {n}."}],
                "max_tokens": 256,
                "temperature": 0.8,
                "seed": n,
                "cache_salt": secrets.token_hex(8),
            }
            try:
                r = await self.client.post("/v1/chat/completions", json=body)
                self.tokens += int(r.json().get("usage", {}).get("completion_tokens", 0))
            except (httpx.HTTPError, ValueError):
                self.errors += 1

    async def __aenter__(self) -> Load:
        self._tasks = [asyncio.create_task(self._worker()) for _ in range(self.concurrency)]
        if self.concurrency:
            await asyncio.sleep(5)  # let the batch fill before the first probe
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


async def collect(args: argparse.Namespace, probes: list[Probe]) -> tuple[list[Record], Meta]:
    """Run the probes at every load level; return the records and the run metadata."""
    records: list[Record] = []
    timeout = httpx.Timeout(300.0)
    limits = httpx.Limits(max_connections=256)
    async with httpx.AsyncClient(base_url=args.url, timeout=timeout, limits=limits) as client:
        version = (await client.get("/version")).json().get("version", "?")
        meta: Meta = {
            "model": args.model,
            "url": args.url,
            "vllm_version": version,
            "seed": args.seed,
            "batch_invariant": args.batch_invariant,
            "cache": args.cache,
            "reps": args.reps,
            "levels": args.levels,
            "load_tokens_per_s": {},
            "load_errors": {},
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        for li, (level, conc) in enumerate(parse_levels(args.levels)):
            async with Load(client, args.model, conc, args.seed + li) as load:
                t0 = time.monotonic()
                for rep in range(args.reps):
                    for p in probes:
                        body: dict[str, Any] = {
                            "model": args.model,
                            "messages": [{"role": "user", "content": p.content}],
                            "max_tokens": p.max_tokens,
                            "temperature": 0,
                            "logprobs": True,
                            "top_logprobs": 2,
                            "prompt_logprobs": 0,
                        }
                        if args.cache == "salted":
                            body["cache_salt"] = secrets.token_hex(8)
                        r = await client.post("/v1/chat/completions", json=body)
                        r.raise_for_status()
                        records.append(parse_chat_response(p.id, level, rep, r.json()))
                    print(f"{level} (concurrency {conc}): rep {rep + 1}/{args.reps}", flush=True)
                meta["load_tokens_per_s"][level] = load.tokens / (time.monotonic() - t0)
                meta["load_errors"][level] = load.errors
    return records, meta


def run_collect(args: argparse.Namespace) -> None:
    """Collect a run and write ``prompts.jsonl``, ``records.jsonl`` and ``meta.json``."""
    check_target(args.url)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    probes = make_prompts(args.prompts, args.seed)
    (out / "prompts.jsonl").write_text(
        "".join(json.dumps(asdict(p)) + "\n" for p in probes), encoding="utf-8"
    )
    records, meta = asyncio.run(collect(args, probes))
    (out / "records.jsonl").write_text(
        "".join(json.dumps(r.to_json()) + "\n" for r in records), encoding="utf-8"
    )
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"wrote {len(records)} records to {out}")


def run_analyze(args: argparse.Namespace) -> None:
    """Write ``summary.json`` and ``summary.md`` for a collected run folder."""
    run = Path(args.run)
    records = [
        Record.from_json(json.loads(line))
        for line in (run / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    summary = analyze(records, reference_level=args.reference)
    (run / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    md = render_markdown(summary, meta)
    (run / "summary.md").write_text(md, encoding="utf-8")
    print(md)


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="send the probes under load (needs a running vLLM)")
    c.add_argument("--url", default=os.environ.get("VLLM_URL", "http://localhost:8000"))
    c.add_argument("--model", default=os.environ.get("VLLM_MODEL", "Qwen/Qwen2.5-1.5B-Instruct"))
    c.add_argument("--out", required=True, help="run folder, e.g. runs/lc-006/default")
    c.add_argument("--prompts", type=int, default=100)
    c.add_argument("--reps", type=int, default=10)
    c.add_argument("--levels", default=DEFAULT_LEVELS, help="name:concurrency,...")
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--cache", choices=["salted", "shared"], default="salted")
    c.add_argument(
        "--batch-invariant",
        action="store_true",
        help="label only: set it when the server runs with VLLM_BATCH_INVARIANT=1",
    )
    a = sub.add_parser("analyze", help="compute statistics for a run folder")
    a.add_argument("run")
    a.add_argument("--reference", default="idle")
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        run_collect(args)
    else:
        run_analyze(args)


if __name__ == "__main__":
    main()
