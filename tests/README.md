# Tests

| Folder | What | Runs in CI | Marker |
|---|---|---|---|
| `unit/` | Pure logic: spec, registry, bit helpers, comparators, detectors, leases | yes | (none) |
| `integration/` | In-process services: FCP apps, proxy and canary against a **fake engine**, orchestrator flow | yes | (none) |
| `gpu/` | Real vLLM + plugin on a small model, run by humans on the GPU box | no | `@pytest.mark.gpu` |
| `k8s/` | Lab cluster | no | `@pytest.mark.k8s` |
| (any) | Timing measurements, e.g. the proxy overhead (NFR-03). `make test-slow`, on the Linux lab box | no | `@pytest.mark.slow` |

Repository-wide checks in `unit/` (LC-001):

- `test_smoke.py` imports every `llm_chaos` module and fails if that loads torch, vllm or kubernetes.
- `test_check_layers.py` tests `scripts/check_layers.py` on small fake source trees and runs it on the real tree.
- `test_check_citations.py` tests `scripts/check_citations.py` (LC-002) on small fake `docs/` folders and runs it on the real docs. Tests can import the scripts in `scripts/` because of `pythonpath` in `pyproject.toml`.

Coverage gates (`make coverage`, [ADR-0007](../docs/adr/0007-coverage-with-pytest-cov.md)): `tests/unit/safety/` must cover every branch of `safety/guard.py`. CI fails below 100 %.

Conventions:

- Mirror the package path: `src/llm_chaos/canary/detectors/cusum.py` → `tests/unit/canary/detectors/test_cusum.py`.
- The fake engine (`tests/fakes/fake_engine.py`, LC-016) is an OpenAI-compatible FastAPI app (`/v1/models`, `/v1/chat/completions`, `/v1/completions`, streaming as vLLM sends it) with deterministic answers (`Repeat exactly: X` → `X`, `What is A + B?` → the sum, otherwise `ok`). Steer it through `app.state.engine` (a `FakeEngine`): `mode` = `healthy`, `slow` (`delay`), `error` (`error_status`) or `corrupt` (`corrupt_prob`, seeded: one character changed, HTTP 200). It records every request it gets. `drift(logprob_delta)` comes with LC-020. Import it as `fakes.fake_engine` (`tests/` is on `pythonpath`).
- `fakes.servers.serve_app(app)` serves an ASGI app on a free `127.0.0.1` port inside the test's event loop. Use it when a test needs real streaming: `httpx.ASGITransport` buffers whole responses.
- Use fake clocks for leases and detectors. No `sleep` in unit tests.
- GPU tests must clean up: every injected fault is recovered in a `finally` or fixture finalizer.
