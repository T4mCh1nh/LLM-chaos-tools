---
description: Run the full task loop for one backlog card (read context → plan → implement → test → docs)
argument-hint: LC-xxx
---

Implement backlog card **$ARGUMENTS** in this repository.

1. Read `AGENTS.md`, then find card $ARGUMENTS in `docs/09-backlog.md`. Read every doc and package README the card mentions, plus the matching context pack in `docs/vibe/README.md`.
2. Check the card's dependencies. If one is not done (its code or spike note is missing), stop and tell me.
3. Restate the goal and each acceptance criterion in your own words.
4. Propose a plan: files to create or change, public interfaces, tests mapped to the acceptance criteria, unknowns. **Stop and wait for my approval.** For cards tagged `[design]`, remind me that R1 must approve.
5. After approval, implement in small slices. Write tests with each slice and run `make lint test` after each one. Do not touch files outside the plan without asking.
6. Never run fault injections or privileged commands. Put them in a fenced block for me to run.
7. When the criteria are met, run the `/check-dod` review on your own diff and fix what it finds.
8. Update the docs and package READMEs the card names (and any contract you changed), then run `make docs`.
9. Finish with a summary for the PR: what changed, the evidence per acceptance criterion, open questions, and proposed follow-up cards.
