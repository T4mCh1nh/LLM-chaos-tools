# `llm_chaos.proxy`: OpenAI-compatible gateway proxy

> Status: not implemented · Cards: LC-016, LC-036 · Owner: R4

## Purpose

The proxy sits between clients and vLLM. It forwards `/v1/chat/completions`, `/v1/completions` and `/v1/models`, streaming included, and executes `api.*` faults. It also counts requests per status code, which gives classic health signals that do not depend on vLLM.

## Responsibilities

- Transparent reverse proxy that supports SSE streaming and adds at most about 2 ms p50 when no fault is active.
- An FCP server on `LLMCHAOS_PROXY_FCP_PORT` (created with `control.create_fcp_app`).
- Fault executors: `api.latency`, `api.error`, `api.stream_cut`, `api.request_mutation`.
- Canary-aware: requests carrying the header `X-LLMChaos-Canary: 1` can be excluded from or targeted by faults through a selector.
- Metrics: `llmchaos_proxy_requests_total{code,route}` and `llmchaos_proxy_latency_seconds`.

## Dependencies

- May import: fastapi, httpx, control, safety, faults.api, observability.
- Must not import: torch, vllm, orchestrator.

## Tests

`tests/integration/proxy/`: the proxy in front of a fake engine. Cover stream passthrough, each fault type, and an overhead micro-benchmark marked `slow`.
