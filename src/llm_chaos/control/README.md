# `llm_chaos.control`: Fault Control Protocol (FCP)

> Status: implemented (LC-012) · Cards: LC-012 · Owner: R1 · Contract: [docs/03-architecture.md, section "Fault Control Protocol"](../../../docs/03-architecture.md#fault-control-protocol-fcp-v0)

## Purpose

This package provides one small HTTP/JSON protocol that **every** injector speaks: the proxy, the node agent and the engine plugin (one server per worker rank). The orchestrator only knows FCP. It never knows how a fault is executed.

## Responsibilities

| Module | Contents |
|---|---|
| `schemas.py` | `InjectRequest`, `LeaseRenewal`, `FaultRecord`, `Health`, `Capabilities`, `PanicResult`, `Problem` (RFC 7807). Requests reject unknown fields; responses ignore them, so older clients keep working |
| `service.py` | `FcpService`: the fault table, leases (dead-man switch), lab guard, audit and metrics, without HTTP. `FcpServerConfig`: identity, token, guard target, features |
| `app.py` | `create_fcp_app(config, executors, *, guard, clock, dispatcher, audit, metrics, runtime) -> FastAPI`: routes, bearer auth, problem responses, and a lifespan that runs the lease reaper and recovers everything on shutdown. The service is `app.state.fcp` |
| `dispatch.py` | `Dispatcher`: where executor calls run. `ThreadDispatcher` (default, `asyncio.to_thread`), `InlineDispatcher` (tests). The engine plugin (LC-030) supplies one that runs calls on the worker thread at the next safe point |
| `client.py` | `FcpClient`: async client with retries and `heartbeat(id, ttl, stop)`; `panic_sender(token)`: the `PanicSender` for `safety.run_panic` |

Injectors only plug in executors (`Fault` subclasses) and a `runtime` object, which every executor receives as `FaultContext.runtime`.

### How a POST is handled

1. Same `id` known: same request → `200` with the record; different request → `409`.
2. Type not executed here → `422`. Lab guard on `config.guard_target` → `403`. Params against the type's model → `400`. All three are audited as `inject`/`rejected` and leave the id free.
3. The id is reserved (state `injecting`), then the executor's `validate()` runs (`400` if it refuses; nothing changed, id freed).
4. The lease is granted (capped by `max_ttl`), then `inject(handle)` runs. On success the state is `active` (`201`). On failure the state is `failed`, recovery runs at once, and the answer is `500`; if that recovery fails too, the lease stays and the reaper retries it.

Recovery (DELETE, TTL, panic, shutdown) always goes through the `LeaseManager`, so it runs once per fault at a time, waits for an injection still in progress, and is retried until it succeeds.

### Client retries

Every FCP call is idempotent, so `FcpClient` retries all of them on a transport error or a `502`/`503`/`504`, with exponential backoff (`retries=3`, `backoff=0.2` s by default). A `500` is an answer and is not retried. Errors raise `FcpError` with `status` and the problem `title`. `heartbeat` renews every `ttl / 3`; it logs transient failures and ends with the error on `404` or `409` (the fault is gone).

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
| GET | `/metrics` | `llmchaos_fault_active`, `llmchaos_fault_injections_total`, `llmchaos_fault_recoveries_total` |

Auth: `Authorization: Bearer $LLMCHAOS_FCP_TOKEN` on every route except `/v1/healthz` and `/metrics`. An empty token refuses to start. Errors: see docs/03, "Errors".

## Dependencies

- May import: `pydantic`, `fastapi`, `httpx`, `llm_chaos.safety`, `llm_chaos.faults` (base and registry).
- Must not import: torch, vllm, orchestrator.

## Tests

`tests/integration/control/`: the app in-process (ASGI transport) with a dummy executor, a `ManualClock` and a real audit file. They cover idempotency, every problem status, lease heartbeat and expiry, recovery waiting for an injection in progress, failed injections and recoveries with retry, panic (and `run_panic` with `panic_sender`), metrics, audit, the lifespan reaper and shutdown recovery, and client retries (respx).
