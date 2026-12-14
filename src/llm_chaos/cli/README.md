# `llm_chaos.cli`: the `llmchaos` command

> Status: not implemented · Cards: LC-015 · Owner: R1

## Planned commands

| Command | Purpose |
|---|---|
| `llmchaos validate <exp.yaml>` | Validate a spec and print the resolved version (defaults + seed) |
| `llmchaos run <exp.yaml> [--dry-run]` | Run an experiment and write `runs/<ts>_<name>/` |
| `llmchaos inject <type> --target <injector> --param k=v --ttl 60s` | Ad-hoc injection (lab only) |
| `llmchaos recover <fault-id> \| --all` | Recover one fault, or all of them |
| `llmchaos panic` | Recover everything on every known injector |
| `llmchaos faults list` | List the registered fault types and which injector runs them |
| `llmchaos canary serve --config canary.yaml` | Run the long-lived canary service |
| `llmchaos canary build-golden ...` | Build and calibrate a golden set against a fault-free engine |
| `llmchaos report <run-dir>` | Re-generate the report |
| `llmchaos spec schema` | Print the JSON Schema of the experiment spec |
| `llmchaos proxy serve` / `node-agent serve` | Start the injector services |

## Rules

- The CLI is the only place where packages are wired together. Business logic lives in the packages.
- Exit codes: 0 ok, 1 experiment failed or aborted, 2 invalid input, 3 guard refused.
- Every command that changes state prints what it is about to do and honours `--dry-run`.
