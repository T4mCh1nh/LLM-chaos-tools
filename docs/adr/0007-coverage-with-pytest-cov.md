# ADR-0007: Measure test coverage with pytest-cov and gate it in CI

- Status: Accepted
- Date: 2026-12-14
- Deciders: R1
- Related: LC-013, NFR-07, [AGENTS.md §6](../../AGENTS.md), `Makefile` (`make coverage`), `.github/workflows/ci.yml`

## Context

LC-013 requires **100 % branch coverage on the lab guard** (`safety/guard.py`). The guard is the one check that stops a fault from reaching a machine that is not a lab, so every branch of it must be exercised by a test. NFR-07 also asks for unit coverage ≥ 70 % on the pure packages.

The fixed tech stack (AGENTS.md §6) had no coverage tool. Without one, "100 %" can only be argued by reading the tests, not measured, and nothing stops a later change from adding an untested branch.

## Decision

- Add `pytest-cov` (which brings `coverage.py`) to the `dev` dependency group.
- Measure branch coverage by default (`[tool.coverage.run] branch = true` in `pyproject.toml`).
- `make coverage` runs the coverage gates. Today there is one: `safety/guard.py` must stay at 100 % branch coverage, measured from `tests/unit/safety/`.
- CI runs `make coverage` in the test job, so a drop fails the PR.

More gates (for example NFR-07's 70 % on pure packages) are added to the same target, each by its own card.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| **pytest-cov** (chosen) | the standard pytest plugin; branch coverage; per-file report with `--include`; one dev dependency | one more dev dependency to keep current |
| `coverage run -m pytest` without the plugin | the same engine, one package fewer | longer commands; no `--cov` options in pytest; most contributors expect the plugin |
| Standard-library `trace` or `sys.monitoring` | no new dependency | `trace` has no branch coverage; `sys.monitoring` needs Python 3.12 (we support 3.11) and custom code |
| No tool, one named test per branch | no dependency | not measured; drifts silently; the card criterion cannot be demonstrated |

## Consequences

- The coverage gate runs in CI and locally (`make coverage`, or the two commands in the Makefile on Windows).
- Coverage only runs in the gate. `make test` stays fast and unchanged.
- The POSIX-only directory fsync in `safety/state_file.py` is covered on Linux (CI) and not on Windows. It is not gated.
- Follow-up: a card for the NFR-07 gate (≥ 70 % unit coverage on pure packages) once more packages exist.
