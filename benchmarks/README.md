# Benchmarks and evaluation campaigns

The research half of the project lives here. The plan is in [docs/07-evaluation-plan.md](../docs/07-evaluation-plan.md).

```text
benchmarks/
  campaigns/            # campaign definitions: a matrix of experiments × seeds × severity (YAML), added by LC-050
  harm/                 # held-out task sets used to measure user-visible harm (e.g. arithmetic word problems)
  analysis/             # notebooks or scripts that turn summaries into tables and figures
                        #   nondeterminism.py: spike LC-006 (temperature-0 stability under load)
  results/
    raw/                # git-ignored: full run directories
    summary/            # committed: summary.json per run + aggregated CSV
    figures/            # committed: final figures used in reports
```

Rules:

- Every figure in a report must be reproducible from `results/summary/` with one command.
- Record the hardware, driver, CUDA, vLLM version and model for every campaign in `results/summary/<campaign>/env.json`.
