---
description: Time-boxed investigation that ends in a spike note (no product code changes)
argument-hint: LC-xxx <question>
---

Run a spike for: **$ARGUMENTS**

- Follow the template and rules in `docs/spikes/README.md`.
- Read the sources. Use an Explore subagent for wide reads, such as the vLLM source at the pinned version from `docs/adr/0002-vllm-first-pinned.md`.
- For every claim, cite the file path, the line range and the version, or a doc URL, or the command and its output.
- Write "unknown" rather than guessing, and propose how to find out.
- Do not modify files under `src/`. Throwaway code goes under `scratch/` and is not committed to main.
- If a command needs the GPU box or privileges, write it out for me to run and wait for the output.
- Save the note as `docs/spikes/<card>-<slug>.md`, update the spikes index table, and propose the ADR text if a decision follows.
