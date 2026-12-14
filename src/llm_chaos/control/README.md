# `llm_chaos.control`: Fault Control Protocol (FCP)

> Status: not implemented · Cards: LC-012 · Owner: R1 · Contract: [docs/03-architecture.md, section "Fault Control Protocol"](../../../docs/03-architecture.md#fault-control-protocol-fcp-v0)

## Purpose

This package provides one small HTTP/JSON protocol that **every** injector speaks: the proxy, the node agent and the engine plugin (one server per worker rank). The orchestrator only knows FCP. It never knows how a fault is executed.

## Responsibilities

- Pydantic schemas: `InjectRequest`, `FaultRecord`, `FaultState`, `Capabilities`, `Problem` (RFC 7807 error).
- `create_fcp_app(executor_registry, guard, lease_manager) -> FastAPI`: a reusable server factory that handles auth, the lab guard, leases, idempotency and errors. Injectors only plug in executors.
- `FcpClient`: async client built on `httpx.AsyncClient`, with retries for idempotent calls and a lease heartbeat helper.

## Endpoints (v0)

| Method | Path | Purpose |
|---|---|---|
| GET | `/v1/healthz` | liveness + injector identity (kind, version, rank) |
| GET | `/v1/capabilities` | fault types this injector can execute + features |
| POST | `/v1/faults` | inject (idempotent on client-supplied `id`) |
| GET | `/v1/faults` · `/v1/faults/{id}` | list / inspect |
| POST | `/v1/faults/{id}/lease` | extend the TTL (heartbeat) |
| DELETE | `/v1/faults/{id}` | recover (idempotent) |
| POST | `/v1/panic` | recover everything now |

Auth: `Authorization: Bearer $LLMCHAOS_FCP_TOKEN`.

## Dependencies

- May import: `pydantic`, `fastapi`, `httpx`, `llm_chaos.safety`, `llm_chaos.faults` (base and registry).
- Must not import: torch, vllm, orchestrator.

## Tests

`tests/integration/control/`: run the app in-process (ASGI transport) with a dummy executor. Cover idempotency, lease expiry leading to auto-recover, guard refusal (403), unknown type (422) and panic.
