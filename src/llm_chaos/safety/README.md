# `llm_chaos.safety`: guards, leases, panic, audit

> Status: implemented (LC-013) · Cards: LC-013 · Owner: R1

## Purpose

This package makes it hard to leave a lab in a broken state, and impossible to inject faults into something that is not a lab.

It imports nothing from the other `llm_chaos` packages (only the shared `llm_chaos.errors`) and no heavy dependency, so every process can use it: the orchestrator, the CLI and every injector.

## Responsibilities

| Component | Module | Behaviour |
|---|---|---|
| `LabGuard` | `guard.py` | Refuses unless `LLMCHAOS_LAB_MODE=1` **and** the target host is in `LLMCHAOS_ALLOWED_TARGETS`. Used by every injector before it injects, and by the orchestrator in PRECHECK. |
| `LeaseManager` | `leases.py` | Each active fault has a lease (`expires_at`). A background task (`run`) calls `recover()` when a lease expires. The orchestrator heartbeats leases, so if the controller dies, faults heal themselves. |
| Panic | `panic.py` + `LeaseManager.recover_all` | `POST /v1/panic` on every known injector, plus `llmchaos panic`. See [Panic](#panic) for the split between this package and `control`/`cli`. |
| `AuditLog` | `audit.py` | Append-only JSONL (`runs/audit.jsonl`): who, what, when, params, seed, result. |
| `StateFile` | `state_file.py` | For faults that change host state (`gpu.throttle`, `infra.network`, `infra.process_pause`), the original values are persisted **before** the change so that recovery works after a crash. |
| Clocks | `clock.py` | `SystemClock` in production. `ManualClock` in tests: it moves only when told to, so lease tests never wait. |

Every error is a `SafetyError` (a subclass of `LLMChaosError`). The subclasses are `GuardRefusedError`, `LeaseError` (with `LeaseNotFoundError` and `LeaseExpiredError`), `RecoveryFailedError`, `AuditLogError`, `StateFileError` and `PanicConfigError`.

## Rules

- Guard checks cannot be disabled by a CLI flag or an argument. Changing them requires an ADR.
- Lease defaults: `ttl = min(spec.ttl, fault.max_ttl)` (`effective_ttl`). The heartbeat interval is `ttl / 3` (`heartbeat_interval`).
- Only injection is guarded. Recovery and panic never consult the guard: undoing a fault must work even after lab mode was switched off.
- The safety layer does no network I/O. Callers that run on an event loop call the file-writing methods (`AuditLog.append`, `StateFile.save`/`remove`) through `asyncio.to_thread`.

## Lab guard

`LabGuard(environ=None)` reads the environment once, when it is built (`os.environ` by default). `evaluate(target)` returns a `GuardDecision(allowed, target, host, reason)`. `check(target)` returns the allowing decision or raises `GuardRefusedError`, which FCP maps to `403` and the CLI to exit code 3.

The guard fails closed:

- Lab mode is on only when the value is exactly `1` (surrounding whitespace ignored). `true`, `yes`, `0` or an unset variable mean off.
- The target may be a host, `host:port`, a URL, `[v6]:port` or an IP address. Hosts are lowercased and lose a trailing dot; IP addresses are compared in their compressed form. A target with no valid host is refused.
- The allow-list is matched **literally**. There is no DNS resolution, so `localhost` does not allow `127.0.0.1`. There are no wildcards: an entry such as `*` or `*.lab` is not a host, so it is dropped with a warning and can never widen the list. An empty list refuses everything.
- Refusal reasons are checked in this order: lab mode, then the host, then the allow-list. Each reason says how to fix it.

## Leases

`LeaseManager(recover, clock=None)` takes the injector's recovery callback, `async (Lease, RecoveryReason) -> None`, which must be idempotent. `RecoveryReason` is `delete`, `ttl` or `panic`, the label values of `llmchaos_fault_recoveries_total`.

| Method | Behaviour |
|---|---|
| `grant(fault_id, ttl, max_ttl=None)` | Starts a lease of `min(ttl, max_ttl)`. The cap also applies to renewals. Refuses a second lease for the same id. |
| `renew(fault_id, ttl=None)` | The heartbeat: the lease now ends `ttl` from now. An **expired lease cannot be renewed** (`LeaseExpiredError`), and a lease that is being recovered cannot be renewed either. A late heartbeat never revives a fault. |
| `recover(fault_id, reason=delete)` | Recovers now and ends the lease (the DELETE path). Idempotent: returns `None` without calling the callback if the fault has no lease. Concurrent callers share one attempt, and cancelling the caller does not stop the attempt. Raises `RecoveryFailedError` if the callback fails. |
| `reap()` | Recovers every expired lease (reason `ttl`) and retries every failed recovery with its original reason. Returns one `RecoveryOutcome` per attempt; it never raises for a failed recovery. |
| `recover_all(reason=panic)` | Recovers every leased fault, expired or not. This is the injector side of panic. One failure never stops the others. |
| `run(stop, poll_interval=1s)` | The dead-man loop: `reap()` every `poll_interval` until `stop` is set. An expired lease is recovered within one interval (NFR-01 allows TTL + 10 s). An error in one tick is logged and the loop goes on; only `stop` or cancelling the loop's own task ends it. |

When the callback raises, or is cancelled, the lease stays registered and every later `reap()` retries it until it succeeds. A cancelled attempt is reported as a failed outcome; it does not stop `reap()` or `recover_all()`. Expiry compares timezone-aware UTC times from the clock. A `LeaseManager` belongs to one event loop and is not thread-safe.

## Audit record (schema version 1)

`AuditLog(path, fsync=True).append(record)` writes one `AuditRecord` as one line with a single `write` on an `O_APPEND` descriptor. Nothing in the package seeks, truncates or rewrites the file. `default_audit_path()` is `$LLMCHAOS_RUNS_DIR/audit.jsonl` (`runs/audit.jsonl` if unset). `read_audit_log(path)` validates every line and names the line number of a bad one. The JSON Schema is `AuditRecord.model_json_schema(by_alias=True)`; unknown keys are rejected.

| Key | Type | Required | Meaning |
|---|---|---|---|
| `schemaVersion` | `1` | yes (default) | bumped on any incompatible change |
| `ts` | RFC 3339 time | yes | when it happened; stored in UTC |
| `actor` | string | yes | who: `user@host` (`default_actor()`) or a service identity |
| `component` | string | yes | which process: `cli`, `orchestrator`, `proxy`, `node-agent`, `engine-plugin` |
| `action` | `inject`, `recover`, `panic` | yes | what was done |
| `result` | `ok`, `rejected`, `failed` | yes | how it ended. A guard refusal is `inject` + `rejected` |
| `faultId`, `faultType` | string | no | the fault concerned |
| `target` | string | no | the host, injector or endpoint acted on |
| `experiment` | string | no | the experiment name |
| `params` | object | no | fault params as sent |
| `seed` | integer | no | the seed used |
| `reason` | string | no | recovery reason (`delete`, `ttl`, `panic`) or the refusal reason |
| `details` | object | no | what the action produced (recovered ids, flips, …) |
| `error` | string | no | the error when `result` is `failed` |

Example line:

```json
{"schemaVersion":1,"ts":"2027-02-01T10:31:00Z","actor":"alice@lab-gpu","component":"engine-plugin","action":"inject","result":"ok","faultId":"kv-bitflip-silent/flip-kv/1","faultType":"model.kv_bitflip","target":"http://127.0.0.1:9410","experiment":"kv-bitflip-silent","params":{"layers":[8,9],"bit":"exponent_msb"},"seed":7,"reason":null,"details":{},"error":null}
```

The per-run `<run>/events.jsonl` is the observability event bus (orchestrator and observability cards), not this log.

## State file

`StateFile(path)` keeps one `StateEntry(fault_id, fault_type, saved_at, original)` per fault, where `original` is the executor's own Pydantic model dumped with `model_dump(mode="json")`. The file is JSON:

```json
{"version": 1, "entries": {"throttle/gpu0/1": {"faultId": "throttle/gpu0/1", "faultType": "gpu.throttle", "savedAt": "2027-02-01T10:31:00Z", "original": {"gpu": 0, "powerLimitWatts": 250.0}}}}
```

- Call `save(entry)` **before** changing the host. Call `remove(fault_id)` after the recovery succeeded; it is idempotent. On start-up, an injector restores everything in `entries()`.
- Every write is atomic: a temporary file in the same directory, fsync, `os.replace`, then (on POSIX) fsync of the directory.
- `save` refuses to overwrite an existing entry. A re-apply after a crash would otherwise replace the true original with already-faulted values.
- A missing file holds no entries. A corrupt file or an unknown version raises `StateFileError` and is never read as empty.
- One process owns a state file. Its location is chosen by the injector that uses it (LC-022, LC-041, LC-043).

## Panic

Panic is split by the layering rules, because this package may not import httpx:

| Piece | Where |
|---|---|
| Injector side: `POST /v1/panic` → `LeaseManager.recover_all()` | `control` server factory (LC-012) |
| Endpoint discovery from `.env`: `endpoints_from_env()` | here |
| Fan-out: `run_panic(endpoints, send, audit=…)` | here |
| The HTTP call, a `PanicSender`: `async (InjectorEndpoint) -> list[str]` | `control.panic_sender(token)`, built on `FcpClient` (LC-012) |
| `llmchaos panic`: discover, then `run_panic` with the client | `cli` (LC-015) |

`endpoints_from_env()` builds `http://127.0.0.1:<port>` endpoints from `LLMCHAOS_PROXY_FCP_PORT` (proxy), `LLMCHAOS_NODE_AGENT_PORT` (node agent) and `LLMCHAOS_ENGINE_FCP_PORT_BASE + rank` for `VLLM_TP_SIZE` ranks (default 1). Unset ports are skipped; a bad value raises `PanicConfigError`. LC-014 writes `runs/<run>/targets.json` before any inject: `{experiment, runId, injectors}`, where `injectors` is a list of `InjectorEndpoint` (`TargetsFile` in `orchestrator/targets.py`). Reading the latest one in `llmchaos panic` is LC-015's part.

`run_panic` calls every injector at once. One unreachable injector never stops the others. It returns a `PanicReport` with one `PanicOutcome` per endpoint, and `report.ok` is true only if all succeeded. An empty endpoint list raises `PanicConfigError`, so a panic that reaches nothing never looks like a success. With an `AuditLog`, it writes one `panic` record per injector; a failure to write the audit is logged and does not hide the result.

## Tests

`tests/unit/safety/`, with no network and no real waiting: the guard matrix and host parsing, leases on a `ManualClock`, the audit format and append-only behaviour, the state-file round-trip and crash cases, and the panic fan-out with a fake sender.

`make coverage` ([ADR-0007](../../../docs/adr/0007-coverage-with-pytest-cov.md)) fails if `guard.py` drops below 100 % branch coverage. CI runs it.
