# ADR-0002: vLLM first, one pinned version

- Status: Accepted. Pin **v0.35.0 proposed by LC-003 on 2026-12-14**; it is confirmed when the baseline run on GPU box A passes
- Date: 2026-12-11 (pin proposed 2026-12-14)
- Deciders: R1, R2
- Related: LC-003, LC-005, RK-01

## Context

Model-state faults need access to engine internals (weights, KV cache tensors, block tables, prefix cache). These internals change between engine releases. We cannot support several engines or versions within 14 weeks.

## Decision

- Implement only **vLLM**, through its `vllm.general_plugins` entry point, which vLLM loads in every process it starts.
- Pin **exactly one** vLLM version (image tag + wheel), recorded below. Every use of an internal cites the file at that version.
- Upgrades follow a procedure: bump the pin on a branch → re-run the LC-005 checklist → run `make test-gpu` → recalibrate the canary sets → update this ADR.

## Pinned version

Evidence and procedure: [LC-003 baseline note](../spikes/LC-003-vllm-baseline.md). Values marked *run* come from `scripts/gpu_check.sh` on GPU box A and are filled in after that run.

| Item | Value |
|---|---|
| vLLM | **v0.35.0** (released 2026-12-08) |
| Image | `vllm/vllm-openai:v0.35.0`; digest: *run* (`image_digest` in `versions.env`). Once known, pin the digest too: `vllm/vllm-openai:v0.35.0@sha256:...` |
| torch / CUDA | torch 2.14.0 / CUDA 13.2.1 in the image (`requirements/cuda.txt:7`, `docker/Dockerfile:25` @ v0.35.0) |
| Python in the image | 3.14 (`docker/Dockerfile:26` @ v0.35.0); the control plane stays on 3.12 (`.python-version`) |
| Host driver | reports CUDA ≥ 13.2 (Linux driver ≥ 595.45.04); exact version: *run* |
| Attention backend / KV block size | *run* (chosen at start-up from the GPU; read from the server log) |
| Dev model | `Qwen/Qwen2.5-1.5B-Instruct` (OD-05) |
| Baseline throughput | *run* (`vllm bench serve`, fixed parameters in `scripts/gpu_check.sh bench`) |

**Why this version.** It was the latest release when we pinned (OD-04: latest stable at W1), so the engine internals that LC-005 and LC-030 study are the current ones. It already has everything the canary needs: `prompt_logprobs` and `cache_salt` on the completions API, prefix caching on by default, `vllm:prefix_cache_*` metrics, and `POST /reset_prefix_cache` behind `VLLM_SERVER_DEV_MODE=1`. **Fallback:** if the baseline run finds a blocking bug, pin v0.34.0 and re-run LC-003. Never mix versions between hosts.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| SGLang first | RadixAttention, prefix sharing is central | smaller ecosystem for plugins; team less familiar |
| Engine-agnostic (black box only) | portable | loses the core novelty (in-engine faults) |
| Fork vLLM | full control | hard to maintain, and users would not adopt it |

## Consequences

- `integrations/vllm` is the only place with vLLM imports, behind an adapter seam, so a future SGLang adapter is possible.
- Users must use the pinned version to run model-state faults. Other fault layers work with any OpenAI-compatible engine.
- The engine image runs Python 3.14 while CI tests the control plane on 3.11 and 3.12. LC-030, which installs `llm-chaos` into the engine image, adds 3.14 to the CI matrix.
- `vllm.entrypoints.openai.api_server` is a deprecated shim at v0.35.0 and goes away in v0.37.0. We start the server with `vllm serve` (the image entrypoint) and never import that module.
