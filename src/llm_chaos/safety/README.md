# `llm_chaos.safety`: guards, leases, panic, audit

> Status: not implemented · Cards: LC-013 · Owner: R1

## Purpose

This package makes it hard to leave a lab in a broken state, and impossible to inject faults into something that is not a lab.

## Responsibilities

| Component | Behaviour |
|---|---|
| `LabGuard` | Refuses unless `LLMCHAOS_LAB_MODE=1` **and** the target host is in `LLMCHAOS_ALLOWED_TARGETS`. Used by every injector and by the orchestrator. |
| `LeaseManager` | Each active fault has a lease (`expires_at`). A background task calls `recover()` when a lease expires. The orchestrator heartbeats leases, so if the controller dies, faults heal themselves. |
| `Panic` | `POST /v1/panic` on every known injector, plus `llmchaos panic`, which reads the injector list from `.env` or `runs/<latest>/targets.json`. |
| `AuditLog` | Append-only JSONL (`runs/audit.jsonl` and `<run>/events.jsonl`): who, what, when, params, seed, result. |
| `StateFile` | For faults that change host state (`gpu.throttle`, `infra.network`), the original values are persisted **before** the change so that recovery works after a crash. |

## Rules

- Guard checks cannot be disabled by a CLI flag. Changing them requires an ADR.
- Lease defaults: `ttl = min(spec.ttl, fault.max_ttl)`. The heartbeat interval is `ttl / 3`.

## Tests

`tests/unit/safety/`: a fake clock for leases, guard matrix and audit format.
