# ADR-0001: Python monorepo managed with uv

- Status: Accepted
- Date: 2026-12-11
- Deciders: R1 (proposed), team
- Related: LC-001, [03-architecture.md](../03-architecture.md)

## Context

The engine plugin must run inside vLLM, which is Python + PyTorch. The control plane (orchestrator, canary, proxy) is mostly network I/O and statistics. The team is strongest in Python, and AI coding agents are most reliable in mainstream Python stacks.

## Decision

- A single repository with a single package `llm_chaos` (src layout), managed with **uv**.
- Control-plane dependencies are core dependencies. torch and vllm are **not** dependencies: the engine plugin uses those provided by the vLLM image. Kubernetes is an optional extra.
- Tooling: ruff (lint + format), mypy strict, pytest. Python ≥ 3.11, 3.12 recommended.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Go control plane + Python plugin | operator-friendly, single binary | two languages and two toolchains for a 5-person, 14-week team; slower vibe coding |
| Multiple packages (uv workspace) | clean dependency isolation | more packaging overhead now. Revisit if the plugin's dependencies become a problem |
| Poetry / pip-tools | familiar | uv is faster and handles Python versions and scripts (PEP 723) |

## Consequences

- One `uv sync` for everyone, and the docs build script uses inline dependencies.
- Layering must be enforced by an import-linter check (LC-001), because a single package makes accidental imports easy.
- A k8s operator, if ever needed, would be a separate project.
