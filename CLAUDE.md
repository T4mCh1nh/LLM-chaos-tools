# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- Start every task in a fresh session with `/implement-task LC-xxx`. One card per session keeps the context small.
- Use plan mode for cards tagged `[design]` and for any change that touches more than three files. Do not edit until the human approves the plan.
- Project slash commands live in `.claude/commands/`:
  - `/implement-task LC-xxx`: the full task loop (read context → plan → implement → test → docs).
  - `/spike <question>`: a time-boxed investigation (for example of vLLM internals) that ends in a note in `docs/spikes/`.
  - `/new-fault <layer.name>`: scaffold a new fault type the way the architecture requires.
  - `/new-probe <kind>`: scaffold a new canary probe kind.
  - `/adr <title>`: record an architecture decision.
  - `/sync-docs`: check that the docs match the code, then rebuild the HTML.
  - `/check-dod`: review the current change against the Definition of Done.
- Use an Explore subagent for wide reads (the vLLM source during a spike, for example) and keep the main context for the implementation.
- Never run privileged or fault-injecting commands yourself. Put them in a fenced block for the human to run.
- Before you finish, run `make lint test` and then `/sync-docs` if any contract or doc changed.
