# `llm_chaos.spec`: experiment specification models

> Status: implemented (LC-010) · Cards: LC-010 · Owner: R1 · Contract doc: [docs/06-experiment-spec.md](../../../docs/06-experiment-spec.md)

## Purpose

This package is the typed, validated, in-memory form of an experiment YAML file (`apiVersion: llmchaos.dev/v1alpha1`). Every other package receives these models, never raw dicts.

## Responsibilities

- Pydantic v2 models: `Experiment`, `Metadata`, `ExperimentSpec`, `Targets`, `LoadSpec`, `CanarySpec`, `SteadyState`, `Hypothesis`, `FaultStep`, `AbortCondition`, `RecoverySpec`, `ReportSpec`.
- A duration type that parses `500ms | 30s | 5m | 1h` into `timedelta` and prints it back in the same format.
- `FaultStep.params` is validated against the params model **registered for its `type`**. The models come from `llm_chaos.faults.registry` (pure param models only).
- A loader: `load_experiment(path) -> Experiment`. Errors carry the field path and the file and line where possible.
- JSON Schema export to `docs/schema/experiment.v1alpha1.json`.
- Defaults resolution: a missing `seed` is generated, and the *resolved* spec is what gets written to the run directory.

## Public interface

```text
load_experiment(path, *, registry=None, seed_factory=None) -> Experiment     # read + validate + resolve
parse_experiment(data, *, registry=None, seed_factory=None) -> Experiment    # same, from a parsed mapping
dump_resolved(exp) -> str                     # YAML with defaults, resolved fault params and the seed
export_json_schema() -> dict[str, object]     # docs/schema/experiment.v1alpha1.json
check_experiment(exp, registry) -> (Experiment, list[SpecIssue])   # the cross-field rules alone
InvalidSpecError(SpecError)                   # .issues: list[SpecIssue(loc, message, line)], .source
Duration                                      # re-exported from llm_chaos.durations
```

| Module | Contents |
|---|---|
| `base.py` | `SpecModel` (camelCase aliases, `extra="forbid"`, frozen), `PositiveDuration`, `HttpUrlStr`, `DnsLabel` |
| `targets.py` | `Targets` and one model per endpoint |
| `canary.py` | `LoadSpec`, `CanarySpec`, `ProbeSetRef`, the `Detector` union (by `kind`), `Condition` |
| `models.py` | `Experiment`, `Metadata`, `ExperimentSpec`, `SteadyState`, `FaultStep`, `RecoverySpec`, `ReportSpec` |
| `checks.py` | the rules that span the spec (docs/06, "Validation rules") |
| `loader.py` | loading, line numbers from the YAML node tree, seed generation, dump, JSON Schema |

The models check each object on its own; `check_experiment` checks across the spec and resolves fault params through the registry (`llm_chaos.faults.registry`, params models only). A missing `seed` is drawn from OS entropy (`secrets`), never from global random state; `seed_factory` makes it deterministic in tests. In the JSON Schema, fault `params` are a free-form object: they are validated against the registry at parse time, so plugin fault types need no new schema.

## Dependencies

- May import: `pydantic`, `yaml`, `llm_chaos.faults.registry` (params only).
- Must not import: anything that does I/O beyond reading the spec file; torch, vllm, httpx, fastapi.

## Tests

`tests/unit/spec/`: every file in `experiments/` loads and round-trips through `dump_resolved`. Each fixture in `tests/unit/spec/fixtures/invalid/` starts with `# expect: <field path> | <message>` and must fail with that issue, a line number and the file name. A test keeps the committed JSON Schema in step with the models.
