# Contributing

## Ground rules

1. **One task card, one branch, one PR.** Cards are in [docs/09-backlog.md](docs/09-backlog.md). Branch name: `feat/LC-xxx-short-name`, `fix/LC-xxx-...` or `docs/LC-xxx-...`.
2. **The specs come first.** If the code needs a contract change (spec schema, FCP, metric, fault params), change the doc in the same PR.
3. **Every PR is reviewed by another human.** AI-written code gets the same review as human-written code, and the PR author answers for all of it.
4. **Safety.** Fault-injection code keeps its TTL lease, idempotent recovery and lab guard. Reviewers check this explicitly.

## Commit messages

```text
LC-031: add weight bit-flip executor with undo log

Optional body: why, trade-offs, links to spike notes or ADRs.
```

## Pull request checklist

Fill in [.github/pull_request_template.md](.github/pull_request_template.md). A PR is mergeable when:

- CI is green (lint, types, unit and integration tests, docs check)
- the card's acceptance criteria are demonstrated
- the docs are updated and `make docs` has been run
- one approval from a teammate

## AI-assisted development

Read [docs/vibe/README.md](docs/vibe/README.md). In short:

- Give the agent the context pack for your area and the card, then ask for a plan first.
- Keep sessions small: one card, one session.
- Run the code. Never merge code that you or the agent have not executed.
- Paste the session summary into the PR under "AI assistance".

## Code review focus

| Area | The reviewer checks |
|---|---|
| Faults | TTL lease, idempotent `recover()`, exact undo, lab guard, seeded randomness |
| Engine plugin | vLLM internals cited with version, no work on the hot path when no fault is active |
| Canary | content-based verdicts, calibration documented, overhead measured |
| Control plane | no torch/vllm imports, async correctness, typed models |
| Everything | tests that actually assert behaviour, docs in sync |
