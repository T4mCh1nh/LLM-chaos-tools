#!/usr/bin/env bash
# LC-004: check the local observability stack started by `make stack-up`.
#
# Read-only: it queries Prometheus, Grafana, the DCGM exporter and vLLM over HTTP and
# writes what it finds to a run folder. It never changes clocks, power, networking or
# processes (AGENTS.md section 9). Run it on the GPU box after `make stack-up`, once
# vLLM has finished loading (docker compose ps shows it healthy).
#
# Usage:
#   scripts/stack_check.sh          all checks
#   scripts/stack_check.sh config   compose and Prometheus config only (no GPU needed)
#
# Environment (read from .env when present, then from the shell):
#   PROMETHEUS_URL          default http://localhost:9090
#   GRAFANA_URL             default http://localhost:3000
#   GRAFANA_ADMIN_PASSWORD  admin password from .env (reads the datasource API)
#   VLLM_URL                default http://localhost:8000
#   OUT                     output folder (default runs/lc-004/<UTC time>); runs/ is git-ignored
#   PY                      Python interpreter for JSON handling (default python3)
#
# Exit status: 0 when every check passes, 1 when a check fails, 2 on a usage error.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT/deploy/compose/docker-compose.yml"

if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi
PROMETHEUS_URL="${PROMETHEUS_URL:-http://localhost:9090}"
GRAFANA_URL="${GRAFANA_URL:-http://localhost:3000}"
VLLM_URL="${VLLM_URL:-http://localhost:8000}"
OUT="${OUT:-$ROOT/runs/lc-004/$(date -u +%Y%m%dT%H%M%SZ)}"
PY="${PY:-$(command -v python3 || command -v python || true)}"

FAILED=0
pass() { printf '  PASS  %s\n' "$*" | tee -a "$OUT/summary.txt"; }
fail() { printf '  FAIL  %s\n' "$*" | tee -a "$OUT/summary.txt"; FAILED=1; }
warn() { printf '  WARN  %s\n' "$*" | tee -a "$OUT/summary.txt"; }
info() { printf '  info  %s\n' "$*" | tee -a "$OUT/summary.txt"; }
section() { printf '\n== %s\n' "$*" | tee -a "$OUT/summary.txt"; }
record() { printf '%s=%s\n' "$1" "$2" >>"$OUT/versions.env"; info "$1=$2"; }

# json FILE EXPR: evaluate a Python expression on the parsed JSON document `d`.
json() { "$PY" -c 'import json,sys; d=json.load(open(sys.argv[1],encoding="utf-8")); print(eval(sys.argv[2]))' "$1" "$2"; }

# Refuse any URL whose host is not localhost or an allowed lab target.
check_target() {
  local url="$1" host
  host="$(printf '%s' "$url" | sed -E 's#^[a-z]+://##; s#[:/].*$##')"
  case ",localhost,127.0.0.1,${LLMCHAOS_ALLOWED_TARGETS:-}," in
    *",$host,"*) ;;
    *) echo "refusing $url: host '$host' is not localhost or in LLMCHAOS_ALLOWED_TARGETS" >&2
       exit 2 ;;
  esac
}

check_config() {
  section "config"
  command -v docker >/dev/null 2>&1 || { fail "docker not found"; return 0; }
  local env_file="$ROOT/.env"
  [[ -f "$env_file" ]] || env_file="$ROOT/.env.example"
  if docker compose -f "$COMPOSE_FILE" --env-file "$env_file" config -q 2>"$OUT/compose-config.txt"; then
    pass "docker compose config is valid (env from $(basename "$env_file"))"
  else
    fail "docker compose config (see $OUT/compose-config.txt)"
  fi
  local tag="${PROMETHEUS_TAG:-v3.17.0}"
  if docker run --rm --entrypoint promtool \
      -v "$ROOT/deploy/prometheus:/etc/prometheus:ro" "prom/prometheus:$tag" \
      check config /etc/prometheus/prometheus.yml >"$OUT/promtool.txt" 2>&1; then
    pass "promtool check config (prometheus.yml + rules)"
  else
    fail "promtool check config (see $OUT/promtool.txt)"
  fi
}

check_images() {
  section "images"
  command -v docker >/dev/null 2>&1 || { info "docker not found: image digests not recorded"; return 0; }
  local svc img
  for svc in vllm dcgm-exporter prometheus grafana; do
    img="$(docker compose -f "$COMPOSE_FILE" --env-file "$ROOT/.env" images -q "$svc" 2>/dev/null | head -1 || true)"
    if [[ -n "$img" ]]; then
      record "image_$svc" "$(docker image inspect --format '{{join .RepoDigests ","}}' "$img" 2>/dev/null || echo "$img")"
    else
      fail "service '$svc' has no running container (is the stack up?)"
    fi
  done
}

check_prometheus() {
  section "prometheus $PROMETHEUS_URL"
  if ! curl -sSf --max-time 10 "$PROMETHEUS_URL/-/ready" >/dev/null 2>&1; then
    fail "Prometheus is not ready"; return 0
  fi
  pass "Prometheus is ready"
  curl -sS --max-time 10 "$PROMETHEUS_URL/api/v1/targets?state=active" -o "$OUT/targets.json"
  local line
  while IFS= read -r line; do
    case "$line" in
      up\ *) pass "target ${line#up }" ;;
      # llm-chaos services (the proxy) run only during experiments.
      *\ llmchaos-*) warn "target is ${line%% *} (runs only during experiments): ${line#* }" ;;
      *) fail "target is ${line%% *}: ${line#* }" ;;
    esac
  done < <(json "$OUT/targets.json" \
    '"\n".join(" ".join([t["health"], t["labels"]["job"], t["scrapeUrl"], t["lastError"]]).strip() for t in d["data"]["activeTargets"])')
  local jobs
  jobs="$(json "$OUT/targets.json" '" ".join(sorted({t["labels"]["job"] for t in d["data"]["activeTargets"]}))')"
  for j in prometheus vllm dcgm; do
    [[ " $jobs " == *" $j "* ]] || fail "job '$j' is not configured"
  done

  # A metric from each exporter must have reached the TSDB.
  local q
  for q in 'vllm:num_requests_running' 'DCGM_FI_DEV_GPU_UTIL'; do
    curl -sS --max-time 10 -G "$PROMETHEUS_URL/api/v1/query" --data-urlencode "query=$q" -o "$OUT/query.json"
    if json "$OUT/query.json" 'len(d["data"]["result"]) > 0' | grep -q True; then
      pass "query '$q' returns $(json "$OUT/query.json" 'len(d["data"]["result"])') series"
    else
      fail "query '$q' returns no series"
    fi
  done
  # dcgm-exporter labels every series with the driver it sees.
  curl -sS --max-time 10 -G "$PROMETHEUS_URL/api/v1/query" \
    --data-urlencode 'query=DCGM_FI_DEV_GPU_UTIL' -o "$OUT/query.json"
  record dcgm_driver "$(json "$OUT/query.json" \
    '",".join(sorted({r["metric"].get("DCGM_FI_DRIVER_VERSION", "?") for r in d["data"]["result"]})) or "?"')"
  record dcgm_gpus "$(json "$OUT/query.json" \
    '",".join(sorted({r["metric"].get("modelName", "?") for r in d["data"]["result"]})) or "?"')"
}

check_grafana() {
  section "grafana $GRAFANA_URL"
  if curl -sS --max-time 10 "$GRAFANA_URL/api/health" -o "$OUT/grafana-health.json" 2>/dev/null \
      && json "$OUT/grafana-health.json" 'd.get("database") == "ok"' | grep -q True; then
    record grafana_version "$(json "$OUT/grafana-health.json" 'd.get("version", "?")')"
    pass "Grafana is healthy"
  else
    fail "Grafana /api/health"; return 0
  fi
  if [[ -z "${GRAFANA_ADMIN_PASSWORD:-}" ]]; then
    fail "GRAFANA_ADMIN_PASSWORD is not set: cannot read the datasource API"; return 0
  fi
  local auth=(-u "admin:$GRAFANA_ADMIN_PASSWORD")
  local code
  code="$(curl -sS --max-time 10 "${auth[@]}" -o "$OUT/grafana-datasource.json" -w '%{http_code}' \
    "$GRAFANA_URL/api/datasources/uid/llmchaos-prometheus" || true)"
  if [[ "$code" == 200 ]] && json "$OUT/grafana-datasource.json" 'd["type"] == "prometheus"' | grep -q True; then
    pass "datasource llmchaos-prometheus is provisioned ($(json "$OUT/grafana-datasource.json" 'd["url"]'))"
  else
    fail "datasource llmchaos-prometheus not found (HTTP $code)"; return 0
  fi
  code="$(curl -sS --max-time 20 "${auth[@]}" -o "$OUT/grafana-datasource-health.json" -w '%{http_code}' \
    "$GRAFANA_URL/api/datasources/uid/llmchaos-prometheus/health" || true)"
  if [[ "$code" == 200 ]]; then
    pass "Grafana can query Prometheus"
  else
    fail "datasource health check (HTTP $code, see $OUT/grafana-datasource-health.json)"
  fi
}

check_vllm() {
  section "vllm $VLLM_URL"
  if curl -sSf --max-time 10 "$VLLM_URL/health" >/dev/null 2>&1; then
    pass "vLLM /health"
  else
    fail "vLLM /health (still loading? see: docker compose logs vllm)"
  fi
}

main() {
  local mode="${1:-all}"
  case "$mode" in all|config) ;; *)
    sed -n '9,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
  esac
  [[ -n "$PY" ]] || { echo "python3 is required" >&2; exit 2; }
  command -v curl >/dev/null 2>&1 || { echo "curl is required" >&2; exit 2; }
  # Check every URL before sending anything.
  check_target "$PROMETHEUS_URL"; check_target "$GRAFANA_URL"; check_target "$VLLM_URL"
  mkdir -p "$OUT"
  echo "LC-004 stack check, mode=$mode, output in $OUT" | tee "$OUT/summary.txt"
  check_config
  if [[ "$mode" == all ]]; then
    check_images
    check_vllm
    check_prometheus
    check_grafana
  fi
  echo
  if (( FAILED )); then echo "Some checks FAILED: see $OUT/summary.txt"; exit 1; fi
  echo "All checks passed. Take the Grafana screenshot for docs/10 (see the LC-004 section)."
}

main "$@"
