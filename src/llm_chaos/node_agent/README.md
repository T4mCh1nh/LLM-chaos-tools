# `llm_chaos.node_agent`: privileged host agent

> Status: not implemented · Cards: LC-022, LC-043 · Owner: R4

## Purpose

The node agent runs on the GPU host: a sidecar container in compose, a DaemonSet in k8s. It executes faults that need host access: `infra.process_*`, `infra.network`, `gpu.*`.

## Responsibilities

- An FCP server on `LLMCHAOS_NODE_AGENT_PORT`.
- Target resolution: engine PID, container or cgroup, GPU index (`CUDA_VISIBLE_DEVICES` mapping).
- Executors: process kill and pause (SIGKILL, SIGSTOP/SIGCONT), compute hog (a subprocess), memory pressure, `nvidia-smi` throttle, and `tc netem`.
- A **state file** for host changes, so that recovery works after an agent crash (see `safety.StateFile`).
- Metrics: `llmchaos_node_fault_active`. GPU metrics come from the DCGM exporter, not from this agent.

## Privileges

It needs `SYS_ADMIN` (for `nvidia-smi` clock and power changes) and `NET_ADMIN` (for `tc`), plus the host PID namespace for process faults. Document the exact capabilities in `deploy/` and request no more than that. Spike [LC-007](../../../docs/spikes/LC-007-gpu-node-privileges.md) measures what the lab box allows (`scripts/node_caps_check.sh`) and decides whether the agent can run as a container or must run as a host process.

## Dependencies

- May import: fastapi, control, safety, faults.infra, faults.gpu, observability. The compute hog may use torch **in its own subprocess only**.
- Must not import: orchestrator, vllm.
