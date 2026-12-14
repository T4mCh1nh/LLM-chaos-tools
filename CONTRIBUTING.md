# Contributing

## Setup

```bash
uv sync                      # dev environment from uv.lock
uv run pre-commit install    # ruff, ruff-format and file hygiene on every commit
make lint test               # what CI runs (see below)
```

Full machine setup, including Windows without `make`, is in [docs/10-dev-environment.md](docs/10-dev-environment.md).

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
- a self-review against the [Definition of Done](AGENTS.md#12-definition-of-done): the project has one developer, so there is no second reviewer, and CI is the independent check

## Continuous integration

[.github/workflows/ci.yml](.github/workflows/ci.yml) runs on every pull request, on every push to `main`, and on demand. It calls the same Makefile targets you run locally:

| Check (status name) | What it runs |
|---|---|
| `Lint, types, layering, docs` | `uv sync --locked`, `make lint` (ruff, ruff format, mypy strict, [import layering](docs/03-architecture.md#layering-rules)), `make docs-check` (HTML up to date, [citations](docs/01-background-related-work.md) match `docs/references.bib`) |
| `Lab stack config (compose + promtool)` | `scripts/stack_check.sh config`: `docker compose config` and `promtool check config` on `deploy/` (LC-004) |
| `Tests (Python 3.11)`, `Tests (Python 3.12)` | `uv sync --locked`, `make test` (unit + integration; no GPU, no k8s), `make coverage` ([coverage gates](docs/adr/0007-coverage-with-pytest-cov.md)) |

`uv sync --locked` fails when `uv.lock` does not match `pyproject.toml`. Run `uv lock` and commit the lockfile with your change. GPU and k8s tests never run in CI. The author runs them on the lab hosts and pastes the output into the PR.

## Branch protection

The repository admin configures these rules once, on GitHub under Settings → Rules → Rulesets (or the classic branch protection rule), for `main`:

- Require a pull request before merging, with **0 required approvals**: the project has one developer, and GitHub does not let authors approve their own PRs. Self-review against the Definition of Done instead.
- Require conversation resolution before merging.
- Require the status checks `Lint, types, layering, docs`, `Lab stack config (compose + promtool)`, `Tests (Python 3.11)` and `Tests (Python 3.12)` to pass, with the branch up to date with `main`.
- Block force pushes and branch deletion.
- Apply the rules to administrators too: no bypass list. (Small doc-only fixes may still go through a PR; it costs one click and keeps CI as the gate.)

If you rename a CI job, update the required status checks in the same PR, or every PR will wait forever on a check that no longer exists.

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
