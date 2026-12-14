# `llm_chaos.loadgen`: traffic generator

> Status: not implemented · Cards: LC-017 · Owner: R5

## Purpose

The load generator produces realistic, reproducible background traffic during experiments, so that faults hit a system under load and the canary competes with real requests.

## Responsibilities

- Patterns: `constant`, `poisson`, `burst` (on/off), driven by a seeded RNG.
- Datasets: `builtin:chat-mix-small` (bundled, a few hundred short prompts under a permissive licence) or a JSONL path.
- OpenAI-compatible client over `httpx.AsyncClient`, with streaming support. It records per-request TTFT, end-to-end latency, tokens and status to `<run>/load.jsonl`.
- Optional **reference capture**: store the outputs of the fault-free phase, so that the evaluation can compute output divergence during the fault.

## Non-goals

This is not a full serving benchmark. For throughput studies, use the vLLM benchmark tools and cite them.
