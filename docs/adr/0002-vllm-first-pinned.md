# ADR-0002: vLLM first, one pinned version

- Status: Accepted (exact version filled in by LC-003)
- Date: 2026-12-11
- Deciders: R1, R2
- Related: LC-003, LC-005, RK-01

## Context

Model-state faults need access to engine internals (weights, KV cache tensors, block tables, prefix cache). These internals change between engine releases. We cannot support several engines or versions within 14 weeks.

## Decision

- Implement only **vLLM**, through its `vllm.general_plugins` entry point, which vLLM loads in every process it starts.
- Pin **exactly one** vLLM version (image tag + wheel), recorded below. Every use of an internal cites the file at that version.
- Upgrades follow a procedure: bump the pin on a branch → re-run the LC-005 checklist → run `make test-gpu` → recalibrate the canary sets → update this ADR.

## Pinned version

| Item | Value |
|---|---|
| vLLM | `TBD (LC-003)` |
| Image | `vllm/vllm-openai:TBD` |
| torch / CUDA | `TBD` |
| Attention backend | `TBD` |

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| SGLang first | RadixAttention, prefix sharing is central | smaller ecosystem for plugins; team less familiar |
| Engine-agnostic (black box only) | portable | loses the core novelty (in-engine faults) |
| Fork vLLM | full control | hard to maintain, and users would not adopt it |

## Consequences

- `integrations/vllm` is the only place with vLLM imports, behind an adapter seam, so a future SGLang adapter is possible.
- Users must use the pinned version to run model-state faults. Other fault layers work with any OpenAI-compatible engine.
