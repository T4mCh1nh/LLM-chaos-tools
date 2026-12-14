---
description: Check that the contract docs match the code on this branch, fix the Markdown, rebuild the HTML
---

Synchronise the docs with the code on this branch.

1. `git diff --name-only main...HEAD` lists the changed files.
2. For each changed package, compare the code with:
   - `src/llm_chaos/<package>/README.md`
   - `docs/03-architecture.md` (FCP endpoints and payloads, metrics, ports, layering)
   - `docs/04-fault-catalog.md` (fault params, types)
   - `docs/05-canary-detection.md` (probe fields, signals)
   - `docs/06-experiment-spec.md` and `experiments/*.yaml` (schema)
3. List every mismatch as a table: doc | section | code says | doc says.
4. Fix the **Markdown** (never `docs/site/`). If the code is wrong rather than the doc, say so instead of changing the doc.
5. Run `make docs` (or `uv run scripts/build_docs.py`) and report the result.
