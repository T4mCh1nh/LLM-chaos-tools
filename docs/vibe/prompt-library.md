# Prompt library

Reusable prompts for any coding agent. Replace `<…>` placeholders. In Claude Code, most of them exist as slash commands (shown next to the title).

## P-01 · Start a task (`/implement-task LC-xxx`)

```text
You are working in the LLM-Chaos repository. Read AGENTS.md first and follow it strictly.

Task: card <LC-xxx> in docs/09-backlog.md.
Context pack: <list files from docs/vibe/README.md#context-packs>.

Before writing any code:
1. Restate the goal and every acceptance criterion in your own words.
2. List the files you will create or change and the public interfaces (signatures + one-line purpose).
3. List the tests you will write, mapped to the acceptance criteria.
4. List any assumption or unknown. If something depends on a vLLM internal, say how you will verify it.
Then STOP and wait for my approval.
```

## P-02 · Implement the next slice

```text
Plan approved. Implement only slice <n>: <description>.
- Write the tests for this slice together with the code.
- Run `make lint test` and fix failures caused by your change.
- Do not touch files outside the plan. If you must, explain why first.
- End with: what you changed, test results, and what the next slice is.
```

## P-03 · Tests first (for pure logic)

```text
For <module/function>, write unit tests first that encode these behaviours: <list>.
Include edge cases: <e.g. bf16 sign bit, empty input, idempotent second call>.
Do not implement the function yet. Show me the tests, then wait.
```

## P-04 · Spike / investigate (`/spike <question>`)

```text
Time-boxed investigation for <LC-xxx>: <question(s)>.
Rules:
- Read the source; do not guess. For every claim, cite file path + line range + version.
- If you cannot confirm something, write "unknown" and propose how to find out.
- Do not modify repository source files; throwaway code goes under scratch/ in a branch.
Output: a note following the template in docs/spikes/README.md, saved as docs/spikes/<LC-xxx>-<slug>.md.
```

## P-05 · Add a new fault type (`/new-fault <layer.name>`)

```text
Add fault type <layer.name> following docs/04-fault-catalog.md and src/llm_chaos/faults/README.md.
Steps:
1. Params model in faults/<layer>/params.py (pure, Pydantic, extra="forbid"), with docstrings per field.
2. Executor in faults/<layer>/<name>.py implementing the Fault contract: validate, inject (with undo log if
   reversible), idempotent recover, status with details. Heavy imports only inside functions.
3. Register it in the registry with injector kind and max_ttl.
4. Tests: params validation, executor logic (CPU arrays where possible), recover idempotency, seeded determinism.
5. Docs: overview row + card in docs/04-fault-catalog.md; example experiment in experiments/.
Propose the plan first and wait for approval.
```

## P-06 · Add a new probe kind (`/new-probe <kind>`)

```text
Add canary probe kind <kind> per docs/05-canary-detection.md and src/llm_chaos/canary/README.md.
Include: record fields (update the "Golden set format" table), comparator, signal it feeds, metrics,
unit tests with the fake engine (healthy vs corrupted), and an overhead estimate per probe.
Verdicts must be content-based only. Plan first, then wait.
```

## P-07 · Self-review against the Definition of Done (`/check-dod`)

```text
Review the current diff (git diff main...HEAD) as a strict senior reviewer.
Check: acceptance criteria of <LC-xxx>, AGENTS.md §8 architecture rules, §9 safety rules, layering table,
test quality (do assertions test behaviour?), error handling, async correctness, seeded randomness,
docs/contract sync. Output a table: issue | severity | file:line | fix. Do not change code yet.
```

## P-08 · Debug a failing test

```text
`<test id>` fails with: <paste output>.
First explain the root cause with evidence (code paths, values). Then propose the minimal fix.
Do not weaken or delete assertions. If the test itself is wrong, explain why and propose the corrected test.
```

## P-09 · Docs sync (`/sync-docs`)

```text
Compare the code changed on this branch with the contract docs: docs/03-architecture.md (FCP, metrics,
layering, ports), docs/04-fault-catalog.md, docs/05-canary-detection.md, docs/06-experiment-spec.md, and the
README.md of every touched package. List every mismatch, update the Markdown (never docs/site/), then run
`make docs`. Report what changed.
```

## P-10 · Write an ADR (`/adr <title>`)

```text
Draft ADR "<title>" using the template in docs/adr/README.md. Context from: <spike / discussion>.
Include at least two real alternatives with honest pros/cons, and the consequences with card IDs.
Number it with the next free number and add it to the ADR index.
```

## P-11 · Explain code to a teammate

```text
Explain <file or package> to a teammate who knows Python but not this project. Cover: purpose, main flow,
key invariants (safety, idempotency), how it is tested, and the 3 most likely ways to break it.
Use short sections, no more than one page.
```

## P-12 · Safe refactor

```text
Refactor <target> to <goal> with NO behaviour change.
1. List the existing tests that cover it; if coverage is weak, add characterisation tests first.
2. Refactor in small steps, running `make test` after each.
3. Public interfaces and metric names must not change unless the card says so.
```

## P-13 · Write a test with the fake engine

```text
Write an integration test for <component> using the fake engine (tests/fakes/fake_engine.py) in mode
<healthy|slow|error|corrupt|drift>. Use httpx ASGI transport, no real network, no sleeps (use fake clocks).
Assert on <metrics/results/events>.
```
