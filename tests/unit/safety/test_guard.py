"""Lab guard (LC-013): the matrix, host parsing and the fail-closed rules.

`make coverage` requires 100 % branch coverage of safety/guard.py from these tests.
"""

from __future__ import annotations

import logging

import pytest

from llm_chaos.errors import LLMChaosError
from llm_chaos.safety.errors import GuardRefusedError, SafetyError
from llm_chaos.safety.guard import (
    ALLOWED_TARGETS_ENV,
    LAB_MODE_ENV,
    LabGuard,
    parse_allowed_targets,
    target_host,
)

LAB_HOSTS = "localhost,127.0.0.1,vllm,proxy"


def _guard(lab_mode: str | None, allowed: str | None = LAB_HOSTS) -> LabGuard:
    env: dict[str, str] = {}
    if lab_mode is not None:
        env[LAB_MODE_ENV] = lab_mode
    if allowed is not None:
        env[ALLOWED_TARGETS_ENV] = allowed
    return LabGuard(env)


# --- The matrix the card asks for: lab mode off/on x target allowed or not ---


@pytest.mark.parametrize(
    ("lab_mode", "target", "allowed"),
    [
        pytest.param("0", "http://vllm:8000", False, id="lab-off/target-allowed"),
        pytest.param("0", "http://prod-db:8000", False, id="lab-off/target-not-allowed"),
        pytest.param("1", "http://vllm:8000", True, id="lab-on/target-allowed"),
        pytest.param("1", "http://prod-db:8000", False, id="lab-on/target-not-allowed"),
    ],
)
def test_guard_matrix(lab_mode: str, target: str, allowed: bool) -> None:
    guard = _guard(lab_mode)

    decision = guard.evaluate(target)

    assert decision.allowed is allowed
    assert decision.target == target
    if allowed:
        assert guard.check(target) == decision
    else:
        with pytest.raises(GuardRefusedError) as excinfo:
            guard.check(target)
        assert excinfo.value.decision == decision


@pytest.mark.parametrize(
    ("value", "lab_mode"),
    [
        ("1", True),
        (" 1\n", True),
        ("0", False),
        ("", False),
        ("true", False),
        ("yes", False),
        ("on", False),
        ("01", False),
        ("1.0", False),
        (None, False),
    ],
)
def test_lab_mode_is_on_only_for_exactly_1(value: str | None, lab_mode: bool) -> None:
    guard = _guard(value)

    assert guard.lab_mode is lab_mode
    assert guard.evaluate("vllm").allowed is lab_mode


# --- Refusal reasons: each failing check names its cause and the fix ---


def test_lab_mode_is_checked_first() -> None:
    decision = _guard("0", allowed=None).evaluate("")

    assert not decision.allowed
    assert LAB_MODE_ENV in decision.reason


@pytest.mark.parametrize("target", ["", "   ", "*", "http://", "local host"])
def test_target_without_a_host_is_refused(target: str) -> None:
    decision = _guard("1").evaluate(target)

    assert not decision.allowed
    assert decision.host is None
    assert "no valid host" in decision.reason


@pytest.mark.parametrize("allowed", [None, "", " , ,", "*", "*.lab,https://*"])
def test_empty_allow_list_refuses_everything(allowed: str | None) -> None:
    guard = _guard("1", allowed=allowed)

    decision = guard.evaluate("localhost")

    assert guard.allowed_targets == frozenset()
    assert not decision.allowed
    assert f"{ALLOWED_TARGETS_ENV} is empty" in decision.reason


def test_host_not_listed_names_the_host() -> None:
    decision = _guard("1").evaluate("https://Prod-DB.example.com:443/v1")

    assert not decision.allowed
    assert decision.host == "prod-db.example.com"
    assert "'prod-db.example.com' is not in" in decision.reason


def test_allowed_decision_carries_the_normalised_host() -> None:
    decision = _guard("1").check("HTTP://VLLM:8000/v1/models")

    assert decision.allowed
    assert decision.host == "vllm"


# --- No ways around the guard ---


def test_wildcard_entries_never_widen_the_list() -> None:
    guard = _guard("1", allowed="*,*.lab,vllm")

    assert guard.allowed_targets == frozenset({"vllm"})
    assert not guard.evaluate("node1.lab").allowed
    assert not guard.evaluate("*").allowed


def test_names_are_not_resolved() -> None:
    guard = _guard("1", allowed="localhost")

    assert guard.evaluate("localhost:9401").allowed
    assert not guard.evaluate("127.0.0.1:9401").allowed


def test_suffix_or_prefix_of_an_allowed_host_is_refused() -> None:
    guard = _guard("1", allowed="vllm")

    for target in ("vllm.attacker.example", "evil-vllm", "vllm-2", "http://vllm.evil:80"):
        assert not guard.evaluate(target).allowed, target


def test_environment_is_read_once_at_construction(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(LAB_MODE_ENV, "1")
    monkeypatch.setenv(ALLOWED_TARGETS_ENV, "vllm")
    guard = LabGuard()
    monkeypatch.setenv(LAB_MODE_ENV, "0")

    assert guard.lab_mode
    assert guard.evaluate("vllm").allowed
    assert not LabGuard().lab_mode


def test_default_environment_is_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(LAB_MODE_ENV, raising=False)
    monkeypatch.delenv(ALLOWED_TARGETS_ENV, raising=False)

    guard = LabGuard()

    assert not guard.lab_mode
    assert guard.allowed_targets == frozenset()


def test_refusal_is_logged_and_is_an_llmchaos_error(caplog: pytest.LogCaptureFixture) -> None:
    with (
        caplog.at_level(logging.WARNING, logger="llm_chaos.safety.guard"),
        pytest.raises(GuardRefusedError) as excinfo,
    ):
        _guard("0").check("vllm")

    assert isinstance(excinfo.value, SafetyError)
    assert isinstance(excinfo.value, LLMChaosError)
    assert str(excinfo.value) == excinfo.value.decision.reason
    assert caplog.records[-1].__dict__["target"] == "vllm"


# --- Host parsing ---


@pytest.mark.parametrize(
    ("target", "host"),
    [
        ("vllm", "vllm"),
        ("  VLLM  ", "vllm"),
        ("vllm:8000", "vllm"),
        ("localhost.", "localhost"),
        ("http://vllm:8000/v1/chat", "vllm"),
        ("https://user:pw@Proxy:9401", "proxy"),
        ("vllm_engine", "vllm_engine"),
        ("127.0.0.1", "127.0.0.1"),
        ("127.0.0.1:9402", "127.0.0.1"),
        ("::1", "::1"),
        ("0:0:0:0:0:0:0:1", "::1"),
        ("[::1]:9401", "::1"),
        ("http://[0:0::1]:9410/v1/healthz", "::1"),
    ],
)
def test_target_host_normalises(target: str, host: str) -> None:
    assert target_host(target) == host


@pytest.mark.parametrize(
    "target",
    ["", "  ", ".", "*", "*.lab", "local host", "http://", "http://[::1", "ho$t", "-vllm"],
)
def test_target_host_rejects_non_hosts(target: str) -> None:
    assert target_host(target) is None


def test_parse_allowed_targets_normalises_and_warns(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="llm_chaos.safety.guard"):
        hosts = parse_allowed_targets(" vllm , PROXY,, http://127.0.0.1:8000 ,*")

    assert hosts == frozenset({"vllm", "proxy", "127.0.0.1"})
    assert [r.__dict__["entry"] for r in caplog.records] == ["*"]
