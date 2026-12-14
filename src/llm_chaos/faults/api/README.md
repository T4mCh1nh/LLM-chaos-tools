# `faults/api`: API-layer faults (executed by the gateway proxy)

| Type | Catalog ID | Priority | Card |
|---|---|---|---|
| `api.latency` | F-API-01 | MVP | LC-016 |
| `api.error` | F-API-02 | MVP | LC-016 |
| `api.stream_cut` | F-API-03 | Should | LC-016 |
| `api.request_mutation` | F-API-04 | Should | LC-036 |

These faults act on requests and responses inside `llm_chaos.proxy`. Selectors (which requests are affected) are shared by all API faults: `probability`, `path`, `model`, `header match`, `exclude_canary`. See [docs/04-fault-catalog.md](../../../../docs/04-fault-catalog.md).
