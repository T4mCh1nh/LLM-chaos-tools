#!/usr/bin/env bash
# LC-003: record the GPU host and check the pinned vLLM baseline.
#
# Read-only by design: it queries the driver, Docker and a running vLLM server and
# writes what it finds to a run folder. It never changes clocks, power, networking or
# processes (AGENTS.md section 9). A human runs it on the GPU box; see
# docs/spikes/LC-003-vllm-baseline.md for the full procedure.
#
# Usage:
#   scripts/gpu_check.sh host     driver, CUDA, GPUs, Docker, NVIDIA Container Toolkit
#   scripts/gpu_check.sh image    versions inside $VLLM_IMAGE (must be pulled already)
#   scripts/gpu_check.sh server   checks against a running server at $VLLM_URL
#   scripts/gpu_check.sh bench    `vllm bench serve` inside $VLLM_CONTAINER
#   scripts/gpu_check.sh all      host + image + server + bench
#
# Environment (read from .env when present, then from the shell):
#   VLLM_IMAGE      pinned image, e.g. vllm/vllm-openai:v0.35.0 (ADR-0002)
#   VLLM_MODEL      served model (default Qwen/Qwen2.5-1.5B-Instruct)
#   VLLM_URL        server base URL (default http://localhost:8000); its host must be
#                   localhost, 127.0.0.1 or listed in LLMCHAOS_ALLOWED_TARGETS
#   VLLM_CONTAINER  container that runs the server (default vllm-baseline)
#   OUT             output folder (default runs/lc-003/<UTC time>); runs/ is git-ignored
#   PY              Python interpreter for JSON handling (default python3)
#
# Exit status: 0 when every check passes, 1 when a check fails, 2 on a usage error.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REQ_DIR="$ROOT/docs/spikes/LC-003-vllm-baseline/requests"
HOT_PREFIX="$ROOT/canary-sets/hot-prefixes/support-bot.txt"

if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi
VLLM_MODEL="${VLLM_MODEL:-Qwen/Qwen2.5-1.5B-Instruct}"
VLLM_URL="${VLLM_URL:-http://localhost:8000}"
VLLM_CONTAINER="${VLLM_CONTAINER:-vllm-baseline}"
OUT="${OUT:-$ROOT/runs/lc-003/$(date -u +%Y%m%dT%H%M%SZ)}"
PY="${PY:-$(command -v python3 || command -v python || true)}"

FAILED=0
pass() { printf '  PASS  %s\n' "$*" | tee -a "$OUT/summary.txt"; }
fail() { printf '  FAIL  %s\n' "$*" | tee -a "$OUT/summary.txt"; FAILED=1; }
info() { printf '  info  %s\n' "$*" | tee -a "$OUT/summary.txt"; }
section() { printf '\n== %s\n' "$*" | tee -a "$OUT/summary.txt"; }
need() { command -v "$1" >/dev/null 2>&1 || { fail "'$1' not found"; return 1; }; }
record() { printf '%s=%s\n' "$1" "$2" >>"$OUT/versions.env"; info "$1=$2"; }

# json FILE EXPR: evaluate a Python expression on the parsed JSON document `d`.
json() { "$PY" -c 'import json,sys; d=json.load(open(sys.argv[1],encoding="utf-8")); print(eval(sys.argv[2]))' "$1" "$2"; }

check_target() {
  local host
  host="$(printf '%s' "$VLLM_URL" | sed -E 's#^[a-z]+://##; s#[:/].*$##')"
  case ",localhost,127.0.0.1,${LLMCHAOS_ALLOWED_TARGETS:-}," in
    *",$host,"*) ;;
    *) echo "refusing $VLLM_URL: host '$host' is not localhost or in LLMCHAOS_ALLOWED_TARGETS" >&2
       exit 2 ;;
  esac
}

check_host() {
  section "host"
  record os "$(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME" || uname -s)"
  record kernel "$(uname -r)"
  if need nvidia-smi; then
    record driver "$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1)"
    local cuda
    cuda="$(nvidia-smi | sed -nE 's/.*CUDA (UMD )?Version: *([0-9.]+).*/\2/p' | head -1)"
    record driver_cuda "$cuda"
    nvidia-smi --query-gpu=index,name,memory.total,compute_cap --format=csv,noheader \
      | while IFS= read -r gpu; do info "gpu: $gpu"; done
    nvidia-smi -q >"$OUT/nvidia-smi-q.txt" 2>&1 || true
    # The pinned image is built for CUDA 13.2 (docker/Dockerfile @ v0.35.0); its toolkit
    # wants a driver that reports CUDA >= 13.2 (Linux driver >= 595.45.04).
    if [[ -n "$cuda" ]] && "$PY" -c "import sys; sys.exit(tuple(map(int,'$cuda'.split('.')[:2])) < (13, 2))"; then
      pass "driver supports CUDA $cuda (>= 13.2)"
    else
      fail "driver reports CUDA '${cuda:-?}'; the pinned image needs >= 13.2"
    fi
  fi
  if need docker; then
    local server
    server="$(docker version --format '{{.Server.Version}}' 2>/dev/null || true)"
    if [[ -n "$server" ]]; then
      record docker "$server"
    else
      fail "Docker daemon unreachable (is it running, and may this user use it?)"
    fi
    if command -v nvidia-ctk >/dev/null 2>&1; then
      record nvidia_ctk "$(nvidia-ctk --version 2>/dev/null | head -1)"
    else
      info "nvidia-ctk not on PATH (NVIDIA Container Toolkit version not recorded)"
    fi
  fi
}

check_image() {
  section "image ${VLLM_IMAGE:-<unset>}"
  [[ -n "${VLLM_IMAGE:-}" ]] || { fail "VLLM_IMAGE is not set"; return 0; }
  need docker || return 0
  if ! docker image inspect "$VLLM_IMAGE" >/dev/null 2>&1; then
    fail "$VLLM_IMAGE is not pulled; run: docker pull $VLLM_IMAGE"
    return 0
  fi
  record image "$VLLM_IMAGE"
  record image_digest "$(docker image inspect --format '{{join .RepoDigests ","}}' "$VLLM_IMAGE")"
  if docker run --rm --entrypoint python3 "$VLLM_IMAGE" -c \
      'import platform, torch, vllm; print(f"vllm={vllm.__version__}\ntorch={torch.__version__}\ntorch_cuda={torch.version.cuda}\npython={platform.python_version()}")' \
      >"$OUT/image-versions.txt" 2>&1; then
    while IFS='=' read -r k v; do record "$k" "$v"; done <"$OUT/image-versions.txt"
  else
    fail "could not read versions inside the image (see $OUT/image-versions.txt)"
  fi
  if docker run --rm --gpus all --entrypoint nvidia-smi "$VLLM_IMAGE" -L >"$OUT/container-gpus.txt" 2>&1; then
    pass "GPUs visible inside the container: $(wc -l <"$OUT/container-gpus.txt")"
  else
    fail "docker --gpus all failed (see $OUT/container-gpus.txt)"
  fi
}

# post NAME FILE: POST a request body to the server, keep request and response.
post() {
  local name="$1" body="$2" path
  path="$(json "$body" 'd.pop("_path")' 2>/dev/null || true)"
  "$PY" - "$body" "$OUT/requests/$name.json" "$VLLM_MODEL" "${SALT:-}" "$HOT_PREFIX" <<'PY'
import json, sys
src, dst, model, salt, hot = sys.argv[1:6]
d = json.load(open(src, encoding="utf-8"))
d.pop("_path", None)
d["model"] = model
if "cache_salt" in d:
    d["cache_salt"] = salt  # random per run, so the request is computed fresh
if d.get("prompt") == "@hot-prefix":
    d["prompt"] = open(hot, encoding="utf-8").read() + "\nQuestion: When do you open?\nAnswer:"
json.dump(d, open(dst, "w", encoding="utf-8"), indent=2)
PY
  curl -sS --max-time 120 -H 'Content-Type: application/json' -d @"$OUT/requests/$name.json" \
    -o "$OUT/responses/$name.json" -w '%{http_code}' "$VLLM_URL$path" || true
}

prefix_hits() {
  { curl -sS --max-time 10 "$VLLM_URL/metrics" || true; } \
    | awk '/^vllm:prefix_cache_hits/ {s += $NF} END {printf "%d\n", s}'
}

check_server() {
  section "server $VLLM_URL"
  check_target
  need curl || return 0
  mkdir -p "$OUT/requests" "$OUT/responses"
  local code
  code="$(curl -sS --max-time 10 -o "$OUT/responses/models.json" -w '%{http_code}' "$VLLM_URL/v1/models" || true)"
  if [[ "$code" == 200 ]] && json "$OUT/responses/models.json" "'$VLLM_MODEL' in [m['id'] for m in d['data']]" | grep -q True; then
    pass "/v1/models serves $VLLM_MODEL"
  else
    fail "/v1/models (HTTP $code) does not list $VLLM_MODEL"; return 0
  fi

  SALT="lc003-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
  code="$(post chat "$REQ_DIR/chat-arithmetic.json")"
  if [[ "$code" == 200 ]]; then
    pass "/v1/chat/completions answered: $(json "$OUT/responses/chat.json" 'repr(d["choices"][0]["message"]["content"])')"
  else
    fail "/v1/chat/completions returned HTTP $code"
  fi

  code="$(post prompt-logprobs "$REQ_DIR/completion-prompt-logprobs.json")"
  if [[ "$code" == 200 ]] && json "$OUT/responses/prompt-logprobs.json" \
      'len(d["choices"][0]["prompt_logprobs"] or []) > 1' | grep -q True; then
    pass "/v1/completions returns prompt_logprobs with cache_salt"
  else
    fail "/v1/completions with prompt_logprobs + cache_salt (HTTP $code)"
  fi

  # Prefix caching: the same long prompt twice must hit the cache; with a fresh
  # cache_salt it must not. Run this on an idle server, or other traffic adds hits.
  local h0 h1 h2
  h0="$(prefix_hits)"
  post hot-prefix-1 "$REQ_DIR/completion-hot-prefix.json" >/dev/null
  post hot-prefix-2 "$REQ_DIR/completion-hot-prefix.json" >/dev/null
  h1="$(prefix_hits)"
  SALT="lc003-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
  post hot-prefix-salted "$REQ_DIR/completion-hot-prefix-salted.json" >/dev/null
  h2="$(prefix_hits)"
  info "vllm:prefix_cache_hits: $h0 -> $h1 (same prompt twice) -> $h2 (fresh cache_salt)"
  (( h1 > h0 )) && pass "prefix cache hit on the repeated prompt" || fail "no prefix cache hit on the repeated prompt"
  (( h2 == h1 )) && pass "a fresh cache_salt forces a cache miss" || fail "the salted request hit the cache"

  curl -sS --max-time 10 "$VLLM_URL/metrics" >"$OUT/metrics.txt" || true
  local m
  for m in vllm:num_requests_running vllm:kv_cache_usage_perc vllm:prefix_cache_queries vllm:prefix_cache_hits; do
    grep -q "^$m" "$OUT/metrics.txt" && pass "/metrics exposes $m" || fail "/metrics lacks $m"
  done

  if command -v docker >/dev/null 2>&1 && docker inspect "$VLLM_CONTAINER" >/dev/null 2>&1; then
    docker logs "$VLLM_CONTAINER" >"$OUT/server.log" 2>&1 || true
    { grep -i -m3 'backend' "$OUT/server.log" || true; } | while IFS= read -r line; do info "log: $line"; done
  else
    info "container '$VLLM_CONTAINER' not found: server log and attention backend not recorded"
  fi
}

check_bench() {
  section "bench (vllm bench serve inside $VLLM_CONTAINER)"
  need docker || return 0
  docker inspect "$VLLM_CONTAINER" >/dev/null 2>&1 || { fail "container '$VLLM_CONTAINER' not running"; return 0; }
  # Fixed parameters so that every re-run of the baseline is comparable (ADR-0002).
  if docker exec "$VLLM_CONTAINER" vllm bench serve --model "$VLLM_MODEL" \
      --dataset-name random --random-input-len 512 --random-output-len 128 \
      --num-prompts 200 --max-concurrency 32 --seed 0 \
      --save-result --result-dir /tmp/lc-003 --result-filename bench.json \
      >"$OUT/bench.txt" 2>&1; then
    mkdir -p "$OUT/bench"
    docker cp "$VLLM_CONTAINER:/tmp/lc-003/bench.json" "$OUT/bench/bench.json" >/dev/null || true
    pass "benchmark saved to $OUT/bench/bench.json"
    { grep -E 'throughput|TTFT|TPOT' "$OUT/bench.txt" || true; } | while IFS= read -r line; do info "$line"; done
  else
    fail "vllm bench serve failed (see $OUT/bench.txt)"
  fi
}

main() {
  local mode="${1:-}"
  case "$mode" in host|image|server|bench|all) ;; *)
    sed -n '9,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
  esac
  [[ -n "$PY" ]] || { echo "python3 is required" >&2; exit 2; }
  mkdir -p "$OUT"
  echo "LC-003 baseline check, mode=$mode, output in $OUT" | tee "$OUT/summary.txt"
  case "$mode" in
    host) check_host ;;
    image) check_image ;;
    server) check_server ;;
    bench) check_bench ;;
    all) check_host; check_image; check_server; check_bench ;;
  esac
  echo
  if (( FAILED )); then echo "Some checks FAILED: see $OUT/summary.txt"; exit 1; fi
  echo "All checks passed. Copy versions.env and the bench numbers into ADR-0002."
}

main "$@"
