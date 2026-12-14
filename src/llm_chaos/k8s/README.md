# `llm_chaos.k8s`: Kubernetes actuator

> Status: not implemented · Cards: LC-040, LC-041 · Owner: R4 · Optional extra: `uv sync --extra k8s`

## Responsibilities

- Target discovery: find the engine pods, the node-agent pods and the FCP endpoints from label selectors (`app.kubernetes.io/part-of=llm-chaos-lab`).
- The `infra.pod_kill` executor (delete a pod with a grace period, or force) through the Kubernetes API.
- A namespace guard: only act in namespaces labelled `llmchaos.dev/allowed=true`. This is in addition to the lab guard.
- Network chaos: ask the node agent on the pod's node to apply `tc` inside the pod's network namespace.

## Rules

- The `kubernetes` import is lazy, so the control plane works without the extra installed.
- Never act on `kube-system` or on unlabelled namespaces, whatever the spec says.
