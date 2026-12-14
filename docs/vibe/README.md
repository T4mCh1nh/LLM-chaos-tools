# Vibe coding playbook

How this team builds LLM-Chaos with AI coding agents **without losing control** of architecture, safety or quality. The rules for agents live in [`AGENTS.md`](../../AGENTS.md). This page is for the humans who drive them.

## Principles

1. **Specs before prompts.** The agent works from written contracts: the architecture, the module READMEs and the task cards. If the spec is unclear, fix the spec first. Do not "prompt around" it.
2. **Small cards, fresh sessions.** One card per session and per branch. Long sessions drift and forget the rules.
3. **Plan, then code.** Ask for a plan first and approve it. Cards tagged `[design]` need R1's approval.
4. **Tests are the guardrail.** The agent writes tests alongside the code. You run them. Nothing merges unexecuted.
5. **Humans own the risky parts.** Privileged commands, GPU runs, fault injection on shared boxes, merges.
6. **The docs move with the code.** A contract change and its doc change go in the same PR.

## Which tool reads what

| Tool | Instruction files it loads | Extras |
|---|---|---|
| Claude Code | `CLAUDE.md` (imports `AGENTS.md`) | slash commands in `.claude/commands/` |
| Cursor | `.cursor/rules/*.mdc` (always-on project rule + glob-scoped rules); also reads `AGENTS.md` | `@file` mentions for context packs |
| GitHub Copilot | `.github/copilot-instructions.md` | use agent mode for multi-file cards |
| Codex / Gemini CLI / others | `AGENTS.md` | n/a |

`AGENTS.md` is canonical. The other files are thin adapters. **When you change a rule, change `AGENTS.md` first**, then the adapters if they repeat it.

## The loop (per card)

```mermaid
flowchart TB
  A["Pick card LC-xxx<br/>branch feat/LC-xxx-…"] --> B["Fresh agent session<br/>+ context pack"]
  B --> C["Agent restates goal<br/>+ proposes plan"]
  C --> D{"Plan OK?<br/>[design] → R1"}
  D -- no --> C
  D -- yes --> E["Implement one slice<br/>+ tests"]
  E --> F["make lint test<br/>(you run or watch)"]
  F -- red --> E
  F -- green --> G{"Card done?"}
  G -- no --> E
  G -- yes --> H["Self-review vs DoD<br/>(P-07)"]
  H --> I["Docs sync + make docs"]
  I --> J["PR + human review<br/>+ AI-assistance note"]
```

1. **Pick** a card from [09-backlog.md](../09-backlog.md) whose dependencies are done. Create the branch.
2. **Open a fresh session.** In Claude Code, run `/implement-task LC-xxx`. Elsewhere, paste prompt **P-01** from the [prompt library](prompt-library.md) with the context pack below.
3. **Review the plan.** Check it against the card's acceptance criteria and the layering rules. Push back on anything that is not on the card.
4. **Implement in slices.** For example: models and tests → core logic and tests → integration. After each slice: `make lint test`.
5. **Self-review.** Run P-07 (or `/check-dod`). Read the diff yourself, then fix what you find.
6. **Sync the docs.** Run P-09 (or `/sync-docs`), then `make docs`.
7. **Open the PR** with the template. Paste the agent's final summary under "AI assistance". Another human reviews it.

## Context packs

Give the agent exactly these files (with `@` mentions in Cursor and Claude Code), plus the card. More is not better.

| Area | Context pack |
|---|---|
| Core (spec, orchestrator, CLI) | `AGENTS.md`, `docs/03-architecture.md`, `docs/06-experiment-spec.md`, `src/llm_chaos/{spec,orchestrator,cli}/README.md`, `experiments/*.yaml` |
| Faults (any layer) | `AGENTS.md`, `docs/04-fault-catalog.md`, `src/llm_chaos/faults/README.md`, the layer README, `src/llm_chaos/control/README.md`, `src/llm_chaos/safety/README.md` |
| Engine plugin | the faults pack + `src/llm_chaos/integrations/vllm/README.md`, `docs/spikes/LC-005-*.md`, `docs/adr/0006-*.md` (after the spike), and the **vLLM source at the pinned version** |
| Canary | `AGENTS.md`, `docs/05-canary-detection.md`, `src/llm_chaos/canary/README.md`, `canary-sets/README.md`, `docs/spikes/LC-006-*.md` |
| Platform | `AGENTS.md`, `docs/03-architecture.md` (deployment views, ports, metrics), `deploy/README.md`, `src/llm_chaos/{proxy,node_agent,k8s,observability}/README.md` |
| Evaluation | `AGENTS.md`, `docs/07-evaluation-plan.md`, `benchmarks/README.md`, `src/llm_chaos/report/README.md` |

## Guardrails that matter for this project

| Risk | Guardrail |
|---|---|
| The agent invents vLLM internals ("`model_runner.kv_cache`" that does not exist) | Engine work starts only after spike LC-005. Require citations (file and version) for every internal, and reject PRs without them. |
| The agent runs a destructive command | AGENTS.md §9. In Claude Code, keep permission prompts on for Bash on the GPU box and never auto-approve `nvidia-smi -pl/-lgc`, `tc`, `kill` or `kubectl delete`. |
| The agent breaks layering (control plane imports torch) | The layering check from LC-001 (`scripts/check_layers.py`, run by `make lint` and CI) and the import smoke test, plus review. |
| The agent "fixes" tests by weakening them | Review the test diffs first. AGENTS.md forbids it. |
| The agent drifts from the contracts | Contract docs are in the context pack, and the PR checklist asks "contract changed → doc updated?". |
| Fake progress (code that never ran) | DoD requires a demonstration: test output or command output pasted in the PR. |
| Secrets leak into prompts or commits | `.env` is git-ignored. Never paste tokens into chats. Use placeholders. |

## Anti-patterns

- "Build the whole canary system." It is too big: split it into cards.
- Accepting a 1,000-line diff you have not read.
- Letting the agent edit `docs/site/` or regenerate the docs by hand-writing HTML.
- Continuing a session across cards ("while you're at it…").
- Asking the agent to "make CI green" without reading why it is red.

## Session note (paste into the PR)

```markdown
### AI assistance
- Tool / model: <e.g. Claude Code, Cursor + model>
- Card: LC-xxx · Sessions: <n>
- What the agent did: <summary from the agent>
- What I changed or rejected: <human edits, rejected suggestions and why>
- How it was verified: <tests, commands, GPU runs, by whom>
```

## Weekly practice

- **Knowledge share** (30 min/week): one person demos what they learned from the agent (a vLLM internal, a testing trick) and adds it to the docs.
- **Rules retro**: when an agent makes the same mistake twice, add a rule to `AGENTS.md` (and to the adapter if needed) in a small PR.
