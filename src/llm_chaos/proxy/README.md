# `llm_chaos.proxy`: OpenAI-compatible gateway proxy

> Status: implemented (LC-016); `api.request_mutation` is LC-036 · Cards: LC-016, LC-036 · Owner: R4

## Purpose

The proxy sits between clients and vLLM. It forwards every request (`/v1/chat/completions`, `/v1/completions`, `/v1/models` and anything else), streaming included, and executes `api.*` faults. It also counts requests per status code, which gives classic health signals that do not depend on vLLM.

## Responsibilities

| Module | Contents |
|---|---|
| `app.py` | `ProxyApp`: the data path, a plain ASGI app (no framework layer on the hot path). `default_upstream_client()`: no read timeout, so the proxy adds no failures of its own |
| `table.py` | `RuleTable`: the active API rules. It is the `runtime` the api.* executors get, so they add and remove rules without importing the proxy |
| `sse.py` | `SseSplitter`: splits a raw SSE stream into events without changing a byte, for `stream_cut` and `between_chunks` |
| `server.py` | `ProxyConfig` (`from_env()`), `build_proxy(config, *, guard, audit, client, sleep, registry) -> Proxy`, `proxy_executors()`, `serve(config)` |

The fault logic lives in `faults/api/`: `rules.py` (selector, `LatencyRule`, `ErrorRule`, `StreamCutRule`) and `executors.py`.

### Data path (`LLMCHAOS_PROXY_PORT`, 8080)

- **No active rule:** the request body is read, hop-by-hop headers are dropped, and the request goes to `LLMCHAOS_PROXY_UPSTREAM`. The response bytes are copied as they arrive (`aiter_raw`), so SSE streams and compressed bodies pass through byte for byte. Nothing is parsed.
- **Active rules:** each rule decides whether the request matches (API selector, see docs/04). Then `api.error` answers without calling upstream; `api.latency` sleeps before forwarding or between SSE events; `api.stream_cut` forwards `afterChunks` events and ends the response unfinished, after holding it open for `stall`. A request keeps the rules it started with, but recovering a `stall` fault releases the streams it holds.
- **Upstream unreachable:** `502` (`504` on a connect timeout) with an OpenAI-style error body. If the engine fails mid-response, the response ends unfinished, as the engine's did.
- **Canary-aware:** `X-LLMChaos-Canary: 1` is forwarded, counted in the `canary` label, and `excludeCanary: true` leaves those requests alone.

### Admin (`LLMCHAOS_PROXY_FCP_PORT`, 9401)

The FCP app from `control.create_fcp_app` (injector `proxy`), with the executors of every proxy fault type that has one. Executors run inline on the event loop: they only change the rule table. The lab guard checks the upstream URL's host on every inject. `/metrics` serves the fault and proxy metrics from one registry. Stopping the proxy recovers every fault.

### Metrics

| Metric | Labels |
|---|---|
| `llmchaos_proxy_requests_total` | `route` (`/v1/chat/completions`, `/v1/completions`, `/v1/models` or `other`), `code`, `canary` (`true`/`false`) |
| `llmchaos_proxy_latency_seconds` | `route`: request start to the last byte sent |

Plus `llmchaos_fault_*` from FCP.

### Overhead (NFR-03)

`tests/integration/proxy/test_proxy_overhead.py` (`make test-slow`) measures the added p50 and p99 on the Linux lab box. It is skipped on Windows: there, httpcore retries a failed `import sniffio` on every request, which costs about 4 ms and hides the proxy's own cost. With that removed, a Windows laptop measured +1.95 ms p50 and +2.63 ms p99 (1000 requests, the client sharing the process).

## Dependencies

- May import: fastapi, starlette, uvicorn, httpx, control, safety, faults, observability.
- Must not import: torch, vllm, orchestrator.

## Tests

- `tests/unit/proxy/`: SSE splitting under any chunking, the rule table.
- `tests/unit/faults/test_api_rules.py`: selectors, seeded probability and jitter, error bodies, the executors with a fake table.
- `tests/integration/proxy/`: the fake engine and the proxy on real localhost sockets (`fakes.servers.serve_app`), the admin API in-process. They cover byte-exact passthrough (SSE, JSON, gzip), each fault through FCP, selectors, canary exclusion, the guard, panic, metrics and audit.
