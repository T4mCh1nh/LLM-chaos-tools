# Architecture Decision Records

An ADR records a decision that is costly to reverse: what was decided, why, and what we gave up. Agents and humans must not silently contradict an accepted ADR. Write a new ADR that supersedes it instead.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-python-monorepo-uv.md) | Python monorepo managed with uv | Accepted |
| [0002](0002-vllm-first-pinned.md) | vLLM first, one pinned version | Accepted (pin v0.35.0 proposed in LC-003; confirmed by the baseline run) |
| [0003](0003-fault-control-protocol-http.md) | One HTTP/JSON Fault Control Protocol for all injectors | Accepted |
| [0004](0004-grafana-and-report-no-custom-ui.md) | Grafana + HTML report instead of a custom web UI | Accepted |
| [0005](0005-markdown-source-of-truth.md) | Markdown is the docs source of truth; HTML is generated | Accepted |
| [0006](0006-engine-plugin-hook.md) | Engine plugin hook point and tensor access | Proposed (spike LC-005; accepted after the proof run) |
| [0007](0007-coverage-with-pytest-cov.md) | Measure test coverage with pytest-cov and gate it in CI | Accepted |

## Template

Copy to `NNNN-short-title.md`, or use `/adr <title>` in Claude Code.

```markdown
# ADR-NNNN: <title>

- Status: Proposed | Accepted | Superseded by ADR-XXXX
- Date: YYYY-MM-DD
- Deciders: <roles>
- Related: <cards, spikes, docs>

## Context
What forces are at play? What problem needs a decision?

## Decision
What we will do, stated plainly.

## Alternatives considered
| Option | Pros | Cons |
|---|---|---|

## Consequences
What becomes easier, what becomes harder, follow-up work (card IDs).
```
