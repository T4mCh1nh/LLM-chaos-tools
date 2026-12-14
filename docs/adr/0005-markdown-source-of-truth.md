# ADR-0005: Markdown is the docs source of truth; HTML is generated

- Status: Accepted
- Date: 2026-12-11
- Deciders: R5
- Related: LC-002, `scripts/build_docs.py`

## Context

The team needs docs in two forms: Markdown (reviewable in PRs, readable by AI agents, diffable) and HTML (browsable by supervisors and reviewers, with rendered diagrams). Maintaining both by hand would drift immediately.

## Decision

- `docs/**/*.md` is the **only** place where documentation is edited.
- `scripts/build_docs.py` (PEP 723 inline dependencies: `markdown`, `pygments`) renders `docs/site/**/*.html`, with a sidebar, a per-page table of contents, syntax highlighting and Mermaid diagrams (rendered in the browser from a CDN; without network they show as code).
- `make docs-check` runs in CI and fails when `docs/site/` is stale.
- The generated HTML is committed, so reviewers can open it without tooling, and can be published with GitHub Pages.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| MkDocs Material | beautiful, search, plugins | extra dependencies and config; site not committed by default |
| Sphinx | API docs | heavier; reStructuredText culture |
| Hand-written HTML | full control | guaranteed drift |

## Consequences

- Links between docs use relative `.md` paths. The builder rewrites them to `.html`.
- If search or API reference becomes necessary, migrate to MkDocs. The content stays the same Markdown.
