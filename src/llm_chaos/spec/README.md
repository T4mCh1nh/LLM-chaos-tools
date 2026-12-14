# `llm_chaos.spec`: experiment specification models

> Status: not implemented · Cards: LC-010 · Owner: R1 · Contract doc: [docs/06-experiment-spec.md](../../../docs/06-experiment-spec.md)

## Purpose

This package is the typed, validated, in-memory form of an experiment YAML file (`apiVersion: llmchaos.dev/v1alpha1`). Every other package receives these models, never raw dicts.

## Responsibilities

- Pydantic v2 models: `Experiment`, `Metadata`, `ExperimentSpec`, `Targets`, `LoadSpec`, `CanarySpec`, `SteadyState`, `Hypothesis`, `FaultStep`, `AbortCondition`, `RecoverySpec`, `ReportSpec`.
- A duration type that parses `500ms | 30s | 5m | 1h` into `timedelta` and prints it back in the same format.
- `FaultStep.params` is validated against the params model **registered for its `type`**. The models come from `llm_chaos.faults.registry` (pure param models only).
- A loader: `load_experiment(path) -> Experiment`. Errors carry the field path and the file and line where possible.
- JSON Schema export to `docs/schema/experiment.v1alpha1.json`.
- Defaults resolution: a missing `seed` is generated, and the *resolved* spec is what gets written to the run directory.

## Planned public interface

```text
load_experiment(path: Path) -> Experiment
parse_experiment(data: Mapping[str, object]) -> Experiment
dump_resolved(exp: Experiment) -> str                 # YAML with defaults + seed filled in
export_json_schema() -> dict[str, object]
Duration                                              # annotated timedelta type
```

## Dependencies

- May import: `pydantic`, `yaml`, `llm_chaos.faults.registry` (params only).
- Must not import: anything that does I/O beyond reading the spec file; torch, vllm, httpx, fastapi.

## Tests

`tests/unit/spec/`: every file in `experiments/` must load. Invalid fixtures in `tests/unit/spec/fixtures/invalid/` must fail with a readable message.
