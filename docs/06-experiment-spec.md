# 06 · Experiment spec (`llmchaos.dev/v1alpha1`)

> Status: **DRAFT**. The schema is implemented by LC-010. The files in `experiments/` are the acceptance fixtures, so change this doc and those files together. Field names are camelCase and enum values are snake_case.

## Skeleton

```yaml
apiVersion: llmchaos.dev/v1alpha1
kind: Experiment
metadata:
  name: <dns-label>                 # [a-z0-9-], ≤ 63 chars
  description: <text>
  labels: {<k>: <v>}
spec:
  seed: <int>                       # optional; generated and recorded if missing
  targets: {...}
  load: {...}                       # optional
  canary: {...}                     # optional, but required for silent-fault experiments
  steadyState: {...}
  faults: [...]
  abort: [...]                      # optional
  recovery: {...}
  report: {...}
```

## Durations

A string with a unit: `500ms`, `30s`, `5m`, `1h`. Parsed into `timedelta`. Bare numbers are rejected.

## `targets`

| Field | Type | Required | Notes |
|---|---|---|---|
| `engine.kind` | `vllm` | yes | only `vllm` in v1 |
| `engine.baseUrl` | URL | yes | OpenAI-compatible base URL |
| `engine.model` | string | yes | served model name |
| `engine.control` | list[URL] | for model and comm faults | engine plugin FCP, one per rank, in rank order |
| `proxy.baseUrl` / `proxy.control` | URL | for api faults or `via: proxy` | |
| `node.control` | URL | for infra and gpu faults | |
| `k8s.namespace` / `k8s.selector` | string | for `infra.pod_kill` | the namespace must carry the allowed label |
| `prometheus.url` | URL | if any `promql` is used | |
| `grafana.url` / `grafana.annotate` | URL / bool | no | annotations need `GRAFANA_API_TOKEN` |

Every host must pass the lab guard (`LLMCHAOS_ALLOWED_TARGETS`).

## `load`

| Field | Type | Default | Notes |
|---|---|---|---|
| `pattern` | `constant`, `poisson`, `burst` | `poisson` | |
| `rps` | float | 2 | mean rate |
| `burst` | `{on, off, multiplier}` | n/a | for `burst` only |
| `dataset` | `builtin:<name>` or a path | `builtin:chat-mix-small` | JSONL of `{messages}` |
| `systemPrompt` | path | none | prepended to every request (creates a hot prefix) |
| `maxTokens` | int | 128 | |
| `stream` | bool | true | |
| `captureReference` | bool | false | store outputs during steady state to measure divergence |

## `canary`

| Field | Type | Default | Notes |
|---|---|---|---|
| `mode` | `embedded` or `external` | `embedded` | `external` reads an existing canary service (`url`) |
| `via` | `proxy` or `engine` | `proxy` | `proxy` is end-to-end; `engine` bypasses the gateway |
| `hotPrefixes` | list[path] | [] | used by `prefix_differential` |
| `probeSets[]` | `{ref, kind, interval}` | n/a | `kind` selects which records of the set to use |
| `detectors[]` | `{name, kind, signal, params, for}` | n/a | kinds: `threshold`, `ewma`, `cusum`; signals: `pass_ratio`, `logprob_drift`, `prefix_divergence`, `replica_disagreement` |
| `budget.maxTokensPerMinute` | int | unlimited | |

## `steadyState`

| Field | Type | Default |
|---|---|---|
| `duration` | duration | `60s` |
| `evalInterval` | duration | `5s` |
| `hypotheses[]` | Condition | at least 1 |

**Condition** (also used by `abort`):

```yaml
- name: canary-healthy
  canary: pass_ratio            # exactly one of: canary (signal name) | promql (query string)
  op: ">="                      # one of < <= > >= == !=
  value: 0.95
  for: 15s                      # optional: must hold continuously this long
```

A hypothesis holds when the condition is true at **every** evaluation in the window, or for the last `for` when `for` is set.

## `faults[]`

| Field | Type | Required | Notes |
|---|---|---|---|
| `name` | string | yes | unique within the experiment |
| `type` | fault type | yes | see the [fault catalog](04-fault-catalog.md) |
| `injector` | `proxy`, `node`, `engine`, `k8s` | yes | must be able to execute `type` (checked in PRECHECK through `/v1/capabilities`) |
| `start` | duration | yes | offset from the **end of steady state** |
| `duration` | duration | no | omit for instantaneous faults (kill) |
| `ttl` | duration | yes | lease. Must be ≥ `duration` and ≤ the fault's `max_ttl` |
| `params` | object | yes | validated against the fault's params model |
| `repeat` | `{count, every}` | no | v2 (LC-044) |

## `abort[]`

A list of Conditions. When any one of them holds, the orchestrator jumps to RECOVER and marks the run `ABORTED`.

## `recovery`

| Field | Type | Default | Notes |
|---|---|---|---|
| `actions` | list of `reset_prefix_cache`, `restart_engine` | [] | run after all faults are recovered |
| `verify` | duration | `60s` | the steady-state hypotheses must hold again within this time |

## `report`

| Field | Type | Default |
|---|---|---|
| `formats` | list of `html`, `json` | `[html, json]` |
| `snapshot` | list of `{name, promql}` | built-in set (error rate, p99, pass ratio, drift) |

## Validation rules (beyond types)

1. Every fault `injector` has the matching `targets.*.control` endpoint.
2. `model.*` and `comm.*` faults need `targets.engine.control`. The number of URLs must equal the TP size reported by the plugins.
3. The timeline must fit: `start + duration ≤ ttl` for every fault.
4. `prefix_differential` probes require `canary.hotPrefixes` or a `prefixRef` in the probe set.
5. `promql` conditions require `targets.prometheus`.
6. Unknown fields are errors (no silent typos).

## Complete example

See [`experiments/30-prefix-cache-poison.yaml`](../experiments/30-prefix-cache-poison.yaml), the demo centrepiece, and the [experiments README](../experiments/README.md) for the full list.
