# `faults/infra`: infrastructure faults (executed by the node agent or the k8s actuator)

| Type | Catalog ID | Priority | Card |
|---|---|---|---|
| `infra.process_kill` | F-INF-01 | MVP | LC-022 |
| `infra.process_pause` | F-INF-02 | Should | LC-022 |
| `infra.network` | F-INF-03 | Should | LC-041 |
| `infra.pod_kill` | F-INF-04 | Should | LC-041 |

Process faults target the engine process by PID, or by container name in compose. Network faults use `tc netem` in the target's network namespace and need `NET_ADMIN`. Pod faults go through the Kubernetes API (`llm_chaos.k8s`). See [docs/04-fault-catalog.md](../../../../docs/04-fault-catalog.md).
