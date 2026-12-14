"""SSE splitting for stream faults (LC-016): events out, bytes unchanged."""

from __future__ import annotations

import itertools

import numpy as np
import pytest

from llm_chaos.proxy import SseSplitter

STREAM = b'data: {"a":1}\n\ndata: {"b":2}\n\n: comment\nevent: x\ndata: y\n\ndata: [DONE]\n\n'


def _split_randomly(data: bytes, rng: np.random.Generator) -> list[bytes]:
    cuts = sorted(set(rng.integers(0, len(data), size=int(rng.integers(0, 12))).tolist()))
    bounds = [0, *cuts, len(data)]
    return [data[a:b] for a, b in itertools.pairwise(bounds)]


@pytest.mark.parametrize("seed", range(30))
def test_any_chunking_gives_the_same_events(seed: int) -> None:
    splitter = SseSplitter()
    events = [
        e
        for chunk in _split_randomly(STREAM, np.random.default_rng(seed))
        for e in splitter.feed(chunk)
    ]
    assert events == [
        b'data: {"a":1}\n\n',
        b'data: {"b":2}\n\n',
        b": comment\nevent: x\ndata: y\n\n",
        b"data: [DONE]\n\n",
    ]
    assert splitter.flush() == b""


@pytest.mark.parametrize("end", [b"\r\n\r\n", b"\r\r"])
def test_other_line_endings(end: bytes) -> None:
    splitter = SseSplitter()
    assert splitter.feed(b"data: 1" + end + b"data: 2" + end[:1]) == [b"data: 1" + end]
    assert splitter.feed(end[1:]) == [b"data: 2" + end]


def test_an_unfinished_event_is_flushed_as_is() -> None:
    splitter = SseSplitter()
    assert splitter.feed(b"data: 1\n\ndata: par") == [b"data: 1\n\n"]
    assert splitter.flush() == b"data: par"
    assert splitter.flush() == b""
