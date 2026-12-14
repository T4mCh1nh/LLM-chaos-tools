# Deployment

Start the local stack with `make stack-up` and check it with `scripts/stack_check.sh`; the steps are in [docs/10](../docs/10-dev-environment.md#lab-stack-lc-004).

| Folder | Content | Card |
|---|---|---|
| `compose/` | Local lab stack for one GPU host: vLLM, DCGM exporter, Prometheus, Grafana | LC-004 |
| `prometheus/` | Scrape config (LC-004) + alert rules (draft until LC-035) | LC-004, LC-035 |
| `grafana/` | Provisioning (datasource + dashboard provider: LC-004) + dashboards (`Classic health` vs `Canary truth`: LC-021) | LC-004, LC-021 |
| `docker/` | Images: `engine` (pinned vLLM + plugin), `llmchaos` (proxy, canary, controller), `node-agent` | LC-030, LC-040 |
| `k8s/` | Kustomize base + overlays for k3s (1 GPU, 2 GPU TP=2) | LC-040 |

## Planned images

- **engine**: `FROM vllm/vllm-openai:<pinned>`, then install `llm-chaos` and start `vllm serve` with `--worker-extension-cls llm_chaos.integrations.vllm.extension.ChaosWorkerExtension` (ADR-0006). Exposes 8000 plus 9410+rank.
- **llmchaos**: slim Python image (no torch) running the proxy, the canary service and the controller.
- **node-agent**: llmchaos + `iproute2` + NVIDIA utilities. Optional torch for the compute hog. Runs privileged in the lab only.

## Planned k8s layout

```text
k8s/
  base/                      # namespace (label llmchaos.dev/allowed=true), engine Deployment, proxy, canary,
                             # node-agent DaemonSet, Services, ServiceMonitors
  overlays/k3s-1gpu/
  overlays/k3s-2gpu-tp2/
```
