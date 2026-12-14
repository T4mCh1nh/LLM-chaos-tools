# Grafana

Provisioning is in place (LC-004); the dashboards are planned (LC-021):

```text
grafana/
  provisioning/
    datasources/prometheus.yml     # points at http://prometheus:9090
    dashboards/llmchaos.yml        # loads JSON from /var/lib/grafana/dashboards
  dashboards/
    llmchaos-overview.json         # row 1 "Classic health", row 2 "Canary truth", fault annotations
    llmchaos-experiment.json       # per-run view filtered by the experiment label
```

The overview dashboard is the demo screen. Row 1 must look **green** during a silent fault while row 2 turns **red**. Keep the layout readable from the back of a defence room: large stat panels and few lines.
