"""Split a raw SSE byte stream into events without changing a byte.

``api.stream_cut`` counts SSE events ("chunks" in the catalog), not TCP reads, and
``api.latency`` with ``where: between_chunks`` sleeps between events. Both need event
boundaries; nothing else in the proxy parses the stream.
"""

from __future__ import annotations

import re

__all__ = ["SseSplitter"]

# An event ends at a blank line; the SSE spec allows LF, CRLF and CR line endings.
_EVENT_END = re.compile(rb"\r\n\r\n|\n\n|\r\r")


class SseSplitter:
    """Feed raw bytes, get back complete events (each with its terminator).

    Joining every returned event and then :meth:`flush` gives back exactly the bytes fed in.
    """

    def __init__(self) -> None:
        self._buffer = b""

    def feed(self, data: bytes) -> list[bytes]:
        """Add ``data`` and return the events it completes."""
        buffer = self._buffer + data
        events: list[bytes] = []
        start = 0
        # A terminator may straddle two reads; searching the joined buffer handles that.
        for match in _EVENT_END.finditer(buffer):
            events.append(buffer[start : match.end()])
            start = match.end()
        self._buffer = buffer[start:]
        return events

    def flush(self) -> bytes:
        """Return the bytes after the last complete event (normally none)."""
        rest, self._buffer = self._buffer, b""
        return rest
