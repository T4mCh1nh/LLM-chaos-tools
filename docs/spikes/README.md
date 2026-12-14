# Spikes

A spike is a **time-boxed investigation** that answers specific questions before we commit to a design. Each spike produces one note here, named `LC-xxx-short-title.md`, and often an ADR.

| Spike | Question | Owner | Status |
|---|---|---|---|
| [LC-003](LC-003-vllm-baseline.md) | Which vLLM do we pin, and does the baseline server give the canary what it needs? (baseline note, not a time-boxed spike) | R2 | pin proposed, run pending |
| [LC-005](LC-005-vllm-internals.md) | How do we hook vLLM workers and reach weights, KV blocks and prefix-cache blocks safely? | R2 | source read, proof run pending |
| [LC-006](LC-006-nondeterminism.md) | How nondeterministic are temperature-0 outputs and logprobs under load? | R3 | tool ready, run pending |
| [LC-007](LC-007-gpu-node-privileges.md) | Can we control GPU clocks and power and use `tc` on our hardware? | R4 | script ready, run pending |

## Rules

- Answer the questions on the card. Write "unknown" rather than guessing.
- Cite sources: a file path and version for code, a URL for docs, the commands run and their output for experiments.
- Throwaway code stays in a branch and is never merged as-is.

## Template

```markdown
# Spike LC-xxx: <title>

- Time box: <days> · Owner: <role> · Date: YYYY-MM-DD
- Environment: <GPU, driver, CUDA, vLLM version, model>

## Questions
1. ...

## Findings
### Q1
Answer, with evidence (file:line @ version, command + output).

## Recommendation
What to build, and which ADR to write or update.

## Open issues
What we still do not know, and the risk this carries.
```
