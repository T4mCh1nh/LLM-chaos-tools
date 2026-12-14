# ADR-0003: One HTTP/JSON Fault Control Protocol for all injectors

- Status: Accepted
- Date: 2026-12-11
- Deciders: R1
- Related: LC-012, [FCP spec](../03-architecture.md#fault-control-protocol-fcp-v0)

## Context

Faults execute in very different places: a gateway proxy, a privileged host agent, and the inside of vLLM worker processes (one per GPU rank). The orchestrator should not care where or how a fault runs.

## Decision

Every injector exposes the same small REST API (FCP v0): health, capabilities, inject (idempotent), inspect, lease heartbeat, recover (idempotent), panic. It is implemented once as a FastAPI app factory in `llm_chaos.control` and reused by every injector. Leases are enforced **on the injector side**, so faults heal even if the controller dies.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| gRPC | typed, streaming | heavier tooling; harder to debug with curl; little benefit at our scale |
| ZeroMQ / Unix sockets into vLLM | low overhead | different mechanisms per injector; hard to secure and debug |
| Kubernetes CRDs + operator | cloud-native | requires k8s even for local experiments; much more work |
| vLLM dev-mode RPC endpoints | no extra server | availability depends on the vLLM version; no leases; couples us to engine APIs |

## Consequences

- Each engine worker rank serves FCP on `base + rank`, so TP deployments expose several endpoints.
- A CRD or operator layer can later be built *on top of* FCP without changing the injectors.
- FCP must be secured: bearer token, localhost bind by default, lab guard.
