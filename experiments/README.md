# Example experiments (spec `llmchaos.dev/v1alpha1`, DRAFT)

These files are the **acceptance fixtures** for the spec parser (LC-010) and the demo scenarios. The schema reference is [docs/06-experiment-spec.md](../docs/06-experiment-spec.md). Edit the spec doc and these files together.

| File | Fault(s) | Expected verdict | Milestone |
|---|---|---|---|
| `00-smoke-latency.yaml` | `api.latency` | `LOUD_DETECTED`, canary stays green (no false alarm) | M1 |
| `10-weight-bitflip.yaml` | `model.weight_bitflip` | `SILENT_DETECTED` (logprob fingerprint) | M2 |
| `20-kv-bitflip-silent.yaml` | `model.kv_bitflip` (periodic) | depends on canary share; this is the point of RQ2 | M2 |
| `30-prefix-cache-poison.yaml` | `model.prefix_cache_corrupt` | `SILENT_DETECTED` (prefix differential); **demo centrepiece** | M2 |
| `40-process-kill.yaml` | `infra.process_kill` | `LOUD_DETECTED` | M1 |
| `50-tp2-straggler.yaml` | `comm.straggler` | `LOUD_DETECTED` (latency) | M3 |

Targets point at the local lab stack (`make stack-up`) and the ports in `.env.example`.
