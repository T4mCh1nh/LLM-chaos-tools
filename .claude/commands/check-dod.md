---
description: Strict self-review of the current change against the card and the Definition of Done
argument-hint: LC-xxx
---

Review the current change (`git diff main...HEAD`) for card **$ARGUMENTS** as a strict senior reviewer. Do not change code during the review.

Check:

1. Every acceptance criterion of the card in `docs/09-backlog.md`: met? Where is the evidence?
2. `AGENTS.md` §8 architecture rules and the layering table in `docs/03-architecture.md`.
3. `AGENTS.md` §9 safety rules (for faults and injectors: TTL lease, idempotent recover, exact undo, lab guard, seeded randomness).
4. Test quality: do the assertions test behaviour? Edge cases? Fake clocks instead of sleeps?
5. Error handling, async correctness (no blocking calls in async), resource clean-up.
6. Contract and doc sync (spec, FCP, metrics, fault params, golden-set format).
7. vLLM internals cited with file and version.

Output one table: issue | severity (blocker, major, minor) | file:line | proposed fix. Then a one-line verdict: ready for human review, or not.
