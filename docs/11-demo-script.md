# 11 · Demo script

The demo shows one idea: **the dashboards say everything is fine, the answers are wrong, and only LLM-Chaos notices.** It is used for the mid-term (LC-038) and the final defence (LC-055).

## Stage setup

| Screen | Content |
|---|---|
| Left (large) | Grafana "LLM-Chaos overview". Top row **Classic health**: request rate, 5xx %, p99 latency, GPU utilisation. Bottom row **Canary truth**: pass ratio, prefix divergence, active alerts, active faults |
| Right top | a chat UI (e.g. Open WebUI) pointed at the proxy `:8080`, using the "Example Bookstore" support-bot system prompt |
| Right bottom | terminal running `llmchaos` |

Before the session: stack up, canary calibrated, load generator at 4 rps, `llmchaos panic` run once, the browser zoomed in.

## Script (about 10 minutes)

| Time | Action | What the audience sees | Talking point |
|---|---|---|---|
| 0:00 | Introduce the support bot; ask it "What are your opening hours?" and "17 × 23?" | correct answers, all panels green | "A normal self-hosted LLM service, monitored the usual way." |
| 1:00 | `llmchaos run experiments/40-process-kill.yaml` (shortened) | 5xx spike, the health row turns red, the canary row turns red too, recovery | "Loud failures: classic monitoring handles these, and we can inject them as well." |
| 3:00 | `llmchaos run experiments/30-prefix-cache-poison.yaml` | a Grafana annotation "fault injected"; the **Classic health row stays green** | "Now one of the most realistic silent failures: corrupted shared KV blocks of the system prompt." |
| 3:30 | Ask the bot the same two questions | wrong or garbled answers, still HTTP 200 and fast | "Every user of this system prompt now gets wrong answers. Look at the dashboard: nothing." |
| 4:00 | Point at the Canary truth row | prefix divergence jumps, the alert fires within about 10–30 s | "The prefix-differential canary compares a cache hit with a fresh computation, and they disagree." |
| 5:00 | The fault window ends → automatic recovery (`reset_prefix_cache`) | the canary returns to green; the bot answers correctly again | "Every fault has a TTL lease and exact recovery. Safe to run." |
| 6:00 | Open `runs/<latest>/report.html` | timeline, verdict `SILENT_DETECTED`, TTD, impact | "Every run is reproducible: seed, spec, events." |
| 7:00 | Results slides | detection matrix, TTD CDF, overhead curve | the research answers (RQ1–RQ3) |
| 9:00 | Q&A | n/a | n/a |

## Failure plan

| Problem | Fallback |
|---|---|
| The GPU box is unreachable | play the recorded video of the same script; show a pre-generated `report.html` |
| The model answers correctly despite the fault | raise the severity (`elementsPerBlock`, more blocks). A pre-tested "strong" variant lives in `experiments/demo/` |
| The canary fires a false alarm before injection | explain the calibration and show the false-alert data. It is honest and still informative |
| The fault does not recover | `llmchaos panic`, then `curl -X POST :8000/reset_prefix_cache`, then restart the engine (known: about 60 s) |

## Rehearsal checklist

- [ ] Fresh `make stack-up`, the model warmed up
- [ ] Canary calibrated on **this** box, same model and vLLM version
- [ ] The demo variant of experiment 30 tested 3× in a row
- [ ] Recording of the full script saved locally (not only in the cloud)
- [ ] Slides with the final figures exported to PDF
