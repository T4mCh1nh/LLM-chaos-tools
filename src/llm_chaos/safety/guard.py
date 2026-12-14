"""Lab guard: refuse to act on anything that is not an allow-listed lab host.

The guard fails closed. It allows an action only when ``LLMCHAOS_LAB_MODE`` is exactly ``1``
**and** the target's host is listed in ``LLMCHAOS_ALLOWED_TARGETS`` (comma-separated). Every
injector checks it before it injects, and the orchestrator checks it in PRECHECK. Recovery and
panic are deliberately not guarded: undoing a fault must always be possible.

Never weaken this module (AGENTS.md §8.4). There is no override flag, no wildcard and no DNS
resolution: the host must be listed literally, so ``localhost`` does not allow ``127.0.0.1``.
Changing these rules needs an ADR.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from collections.abc import Mapping
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from llm_chaos.safety.errors import GuardRefusedError

__all__ = [
    "ALLOWED_TARGETS_ENV",
    "LAB_MODE_ENV",
    "GuardDecision",
    "LabGuard",
    "parse_allowed_targets",
    "target_host",
]

logger = logging.getLogger(__name__)

LAB_MODE_ENV = "LLMCHAOS_LAB_MODE"
ALLOWED_TARGETS_ENV = "LLMCHAOS_ALLOWED_TARGETS"

# Lowercase DNS-style names. Docker Compose service names may contain "_". Anything else,
# such as "*" or "*.lab", is not a host: it can never match, so it can never widen the list.
_HOSTNAME = re.compile(r"[a-z0-9_]([a-z0-9_.-]*[a-z0-9_])?")


class GuardDecision(BaseModel):
    """The outcome of one guard check.

    Attributes:
        allowed: True only if lab mode is on and the host is allow-listed.
        target: The target exactly as the caller passed it.
        host: The normalised host read from the target, or None if none could be read.
        reason: Why the action is allowed or refused; a refusal also says how to fix it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    target: str
    host: str | None
    reason: str


def _as_ip(text: str) -> str | None:
    try:
        return ipaddress.ip_address(text).compressed
    except ValueError:
        return None


def target_host(target: str) -> str | None:
    """Read the host from a target and normalise it.

    Accepts a host, ``host:port``, a URL, ``[v6]:port`` or a bare IP address. Hosts are
    lowercased and lose a trailing dot; IP addresses are written in their compressed form.

    Args:
        target: The target as written in a spec, an FCP request or the environment.

    Returns:
        The normalised host, or None if the target holds no valid host name or IP address.
    """
    text = target.strip()
    if not text:
        return None
    ip = _as_ip(text)
    if ip is not None:
        return ip
    try:
        host = urlsplit(text if "://" in text else f"//{text}").hostname
    except ValueError:  # e.g. an unclosed "[" in an IPv6 URL
        return None
    if host is None:
        return None
    host = host.rstrip(".")
    ip = _as_ip(host)
    if ip is not None:
        return ip
    if _HOSTNAME.fullmatch(host) is None:
        return None
    return host


def parse_allowed_targets(raw: str) -> frozenset[str]:
    """Parse the comma-separated allow-list into normalised hosts.

    Entries that hold no valid host (such as ``*``) are dropped with a warning, so a typo or
    a wildcard makes the list stricter, never wider.

    Args:
        raw: The value of ``LLMCHAOS_ALLOWED_TARGETS``.

    Returns:
        The set of allowed hosts. Empty if nothing valid is listed.
    """
    hosts: set[str] = set()
    for item in raw.split(","):
        host = target_host(item)
        if host is not None:
            hosts.add(host)
        elif item.strip():
            logger.warning(
                "ignoring invalid entry in %s: %r",
                ALLOWED_TARGETS_ENV,
                item.strip(),
                extra={"entry": item.strip()},
            )
    return frozenset(hosts)


class LabGuard:
    """Allows an action only in lab mode and only on an allow-listed host.

    The environment is read once, when the guard is built. There is intentionally no
    argument that turns the guard off.

    Args:
        environ: The environment to read. Defaults to ``os.environ``; tests pass a dict.
    """

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        env = os.environ if environ is None else environ
        self._lab_mode = env.get(LAB_MODE_ENV, "").strip() == "1"
        self._allowed = parse_allowed_targets(env.get(ALLOWED_TARGETS_ENV, ""))

    @property
    def lab_mode(self) -> bool:
        """Whether ``LLMCHAOS_LAB_MODE`` was exactly ``1``."""
        return self._lab_mode

    @property
    def allowed_targets(self) -> frozenset[str]:
        """The normalised allow-listed hosts."""
        return self._allowed

    def evaluate(self, target: str) -> GuardDecision:
        """Decide whether an action on ``target`` is allowed, without raising.

        Args:
            target: A host, ``host:port`` or URL.

        Returns:
            The decision. Lab mode is checked first, then the host, then the allow-list.
        """
        host = target_host(target)
        if not self._lab_mode:
            reason = (
                f"lab mode is off: {LAB_MODE_ENV} must be exactly 1, "
                "and it should be set on lab hosts only"
            )
        elif host is None:
            reason = f"no valid host in target {target!r}: pass a host name, host:port or URL"
        elif not self._allowed:
            reason = f"{ALLOWED_TARGETS_ENV} is empty: list the lab hosts, comma-separated"
        elif host not in self._allowed:
            reason = (
                f"host {host!r} is not in {ALLOWED_TARGETS_ENV}: "
                "add it there only if it is a lab host"
            )
        else:
            return GuardDecision(
                allowed=True, target=target, host=host, reason="lab mode on, host allow-listed"
            )
        return GuardDecision(allowed=False, target=target, host=host, reason=reason)

    def check(self, target: str) -> GuardDecision:
        """Require that an action on ``target`` is allowed.

        Args:
            target: A host, ``host:port`` or URL.

        Returns:
            The allowing decision; its ``host`` is the normalised host.

        Raises:
            GuardRefusedError: If the guard refuses. The error carries the decision.
        """
        decision = self.evaluate(target)
        if not decision.allowed:
            logger.warning(
                "lab guard refused %r: %s",
                target,
                decision.reason,
                extra={"target": target, "host": decision.host, "reason": decision.reason},
            )
            raise GuardRefusedError(decision)
        return decision
