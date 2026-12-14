# Tests

| Folder | What | Runs in CI | Marker |
|---|---|---|---|
| `unit/` | Pure logic: spec, registry, bit helpers, comparators, detectors, leases | yes | (none) |
| `integration/` | In-process services: FCP apps, proxy and canary against a **fake engine**, orchestrator flow | yes | (none) |
| `gpu/` | Real vLLM + plugin on a small model, run by humans on the GPU box | no | `@pytest.mark.gpu` |
| `k8s/` | Lab cluster | no | `@pytest.mark.k8s` |

Repository-wide checks in `unit/` (LC-001):

- `test_smoke.py` imports every `llm_chaos` module and fails if that loads torch, vllm or kubernetes.
- `test_check_layers.py` tests `scripts/check_layers.py` on small fake source trees and runs it on the real tree.
- `test_check_citations.py` tests `scripts/check_citations.py` (LC-002) on small fake `docs/` folders and runs it on the real docs. Tests can import the scripts in `scripts/` because of `pythonpath` in `pyproject.toml`.

Coverage gates (`make coverage`, [ADR-0007](../docs/adr/0007-coverage-with-pytest-cov.md)): `tests/unit/safety/` must cover every branch of `safety/guard.py`. CI fails below 100 %.

Conventions:

- Mirror the package path: `src/llm_chaos/canary/detectors/cusum.py` → `tests/unit/canary/detectors/test_cusum.py`.
- The fake engine (`tests/fakes/fake_engine.py`, created by LC-016 or LC-019) is an OpenAI-compatible FastAPI app with switchable behaviours: `healthy`, `slow`, `error`, `corrupt(prob)`, `drift(logprob_delta)`.
- Use fake clocks for leases and detectors. No `sleep` in unit tests.
- GPU tests must clean up: every injected fault is recovered in a `finally` or fixture finalizer.
