#!/usr/bin/env bash
# LC-007: can this GPU host support gpu.throttle (LC-043) and infra.network (LC-041)?
#
# A human runs it on the GPU box. Three modes:
#   scripts/node_caps_check.sh read      read-only inventory (default): user, capabilities,
#                                        nvidia-smi clocks and power limits, tc/netem, Docker,
#                                        the engine container's privileges
#   scripts/node_caps_check.sh try-gpu   PRIVILEGED: lock clocks (-lgc) and lower the power limit
#                                        (-pl) under a short matmul load, then restore them
#   scripts/node_caps_check.sh try-net   PRIVILEGED: add a netem delay in the engine container's
#                                        network namespace, measure it, then remove it
#
# The try-* modes change host state, so they refuse to run unless LLMCHAOS_LAB_MODE=1, the
# user is root and LLMCHAOS_CONFIRM=yes (or you answer "yes" at the prompt). They restore
# what they changed on exit, including on Ctrl-C (trap). AI agents never run them
# (AGENTS.md section 9). Procedure and decision rules: docs/spikes/LC-007-gpu-node-privileges.md
#
# Environment (read from .env when present, then from the shell):
#   GPU               GPU index for try-gpu (default 0)
#   LOCK_MHZ          clock to lock to in try-gpu (default: half the max graphics clock)
#   LOAD_SECONDS      length of each matmul load (default 20)
#   VLLM_IMAGE        image that provides python3 + torch for the load (ADR-0002)
#   ENGINE_CONTAINER  engine container for try-net (default llmchaos-lab-vllm-1, from make stack-up)
#   DELAY_MS          netem delay for try-net (default 100)
#   VLLM_URL          URL measured in try-net (default http://localhost:8000)
#   OUT               output folder (default runs/lc-007/<UTC time>); runs/ is git-ignored
#
# Exit status: 0 when every check passes, 1 when a check fails, 2 on a usage or guard error.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi
GPU="${GPU:-0}"
LOAD_SECONDS="${LOAD_SECONDS:-20}"
ENGINE_CONTAINER="${ENGINE_CONTAINER:-llmchaos-lab-vllm-1}"
DELAY_MS="${DELAY_MS:-100}"
VLLM_URL="${VLLM_URL:-http://localhost:8000}"
OUT="${OUT:-$ROOT/runs/lc-007/$(date -u +%Y%m%dT%H%M%SZ)}"

FAILED=0
pass() { printf '  PASS  %s\n' "$*" | tee -a "$OUT/summary.txt"; }
fail() { printf '  FAIL  %s\n' "$*" | tee -a "$OUT/summary.txt"; FAILED=1; }
info() { printf '  info  %s\n' "$*" | tee -a "$OUT/summary.txt"; }
section() { printf '\n== %s\n' "$*" | tee -a "$OUT/summary.txt"; }
record() { printf '%s=%s\n' "$1" "$2" >>"$OUT/findings.env"; info "$1=$2"; }
has() { command -v "$1" >/dev/null 2>&1; }
q() { nvidia-smi -i "$GPU" --query-gpu="$1" --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' '; }

# ---------------------------------------------------------------- read-only inventory
read_host() {
  section "host"
  record user "$(id -un) (uid $(id -u))"
  if [[ "$(id -u)" == 0 ]]; then record root yes
  elif has sudo && sudo -n true 2>/dev/null; then record root "via passwordless sudo"
  else record root no; fi
  record kernel "$(uname -r)"
  local virt ctr
  virt="$(systemd-detect-virt 2>/dev/null || true)"
  ctr="$(systemd-detect-virt -c 2>/dev/null || true)"
  [[ -z "$ctr" && -f /.dockerenv ]] && ctr=docker
  record virtualization "${virt:-unknown}"
  record in_container "${ctr:-unknown}"
  record cgroup_fs "$(stat -fc %T /sys/fs/cgroup 2>/dev/null || echo unknown)"
  local capeff
  capeff="$(awk '/^CapEff/ {print $2}' /proc/self/status 2>/dev/null || true)"
  record shell_capeff "${capeff:-unknown}"
  if [[ -n "$capeff" ]] && has capsh; then info "decoded: $(capsh --decode="$capeff")"; fi
}

read_gpu() {
  section "gpu $GPU"
  has nvidia-smi || { fail "nvidia-smi not found"; return 0; }
  nvidia-smi -h >"$OUT/nvidia-smi-help.txt" 2>&1 || true
  nvidia-smi -i "$GPU" -q -d CLOCK,SUPPORTED_CLOCKS,POWER,PERFORMANCE >"$OUT/nvidia-smi-clocks-power.txt" 2>&1 || true
  record gpu_name "$(nvidia-smi -i "$GPU" --query-gpu=name --format=csv,noheader 2>/dev/null | head -1)"
  record driver "$(q driver_version)"
  record persistence_mode "$(q persistence_mode)"
  record clocks_gr_now "$(q clocks.gr) MHz"
  record clocks_gr_max "$(q clocks.max.gr) MHz"
  record power_limit "$(q power.limit) W"
  record power_default_limit "$(q power.default_limit) W"
  record power_min_max "$(q power.min_limit)..$(q power.max_limit) W"
  local opt
  for opt in -lgc -rgc -pl -lmc; do
    if grep -q -- "$opt" "$OUT/nvidia-smi-help.txt"; then info "nvidia-smi documents $opt"; else info "nvidia-smi does not list $opt"; fi
  done
  if grep -qi "Supported Clocks" "$OUT/nvidia-smi-clocks-power.txt" && ! grep -qi "N/A" <(grep -A2 -i "Supported Clocks" "$OUT/nvidia-smi-clocks-power.txt"); then
    info "supported clock list available (see nvidia-smi-clocks-power.txt)"
  else
    info "supported clock list is N/A on this GPU or driver"
  fi
}

read_net() {
  section "network tools"
  if has tc; then record tc "$(tc -V 2>&1 | head -1)"; else fail "tc (iproute2) not on the host"; fi
  has nsenter && record nsenter yes || fail "nsenter (util-linux) not on the host"
  local mods="/lib/modules/$(uname -r)"
  if lsmod 2>/dev/null | grep -q '^sch_netem'; then record netem loaded
  elif grep -qs 'sch_netem' "$mods/modules.builtin"; then record netem builtin
  elif find "$mods" -name 'sch_netem.ko*' 2>/dev/null | grep -q .; then record netem "module available (loads on first use)"
  else fail "sch_netem not found for kernel $(uname -r): netem will not work"; fi
}

read_docker() {
  section "docker"
  has docker || { fail "docker not found"; return 0; }
  local sec cg
  sec="$(docker info --format '{{join .SecurityOptions ","}}' 2>/dev/null)" || { fail "Docker daemon unreachable"; return 0; }
  cg="$(docker info --format '{{.CgroupDriver}} v{{.CgroupVersion}}' 2>/dev/null)" || cg=unknown
  record docker_security "$sec"
  record docker_cgroup "$cg"
  if docker inspect "$ENGINE_CONTAINER" >/dev/null 2>&1; then
    record engine_privileges "$(docker inspect --format 'privileged={{.HostConfig.Privileged}} capAdd={{.HostConfig.CapAdd}} pid={{.HostConfig.PidMode}} net={{.HostConfig.NetworkMode}}' "$ENGINE_CONTAINER")"
    record engine_pid "$(docker inspect --format '{{.State.Pid}}' "$ENGINE_CONTAINER")"
    record engine_has_tc "$(docker exec "$ENGINE_CONTAINER" sh -c 'command -v tc || echo no' 2>/dev/null)"
    record engine_has_nsenter "$(docker exec "$ENGINE_CONTAINER" sh -c 'command -v nsenter || echo no' 2>/dev/null)"
  else
    info "engine container '$ENGINE_CONTAINER' not running (start it with make stack-up)"
  fi
}

# ---------------------------------------------------------------- privileged trials
guard() {
  [[ "${LLMCHAOS_LAB_MODE:-0}" == 1 ]] || { echo "refusing: LLMCHAOS_LAB_MODE is not 1" >&2; exit 2; }
  [[ "$(id -u)" == 0 ]] || { echo "refusing: run as root (sudo -E $0 $1)" >&2; exit 2; }
  if [[ "${LLMCHAOS_CONFIRM:-}" != yes ]]; then
    [[ -t 0 ]] || { echo "refusing: set LLMCHAOS_CONFIRM=yes to run $1 without a terminal" >&2; exit 2; }
    local answer
    read -r -p "$1 changes host state on $(hostname) and restores it on exit. Type yes to go on: " answer
    [[ "$answer" == yes ]] || { echo "aborted" >&2; exit 2; }
  fi
}

# load LABEL: run a fp16 matmul load on $GPU while sampling clocks and power.
load() {
  local label="$1"
  nvidia-smi -i "$GPU" --query-gpu=clocks.gr,power.draw --format=csv,noheader,nounits -lms 500 \
    >"$OUT/samples-$label.csv" 2>/dev/null &
  local sampler=$!
  docker run --rm --gpus "device=$GPU" --entrypoint python3 "$VLLM_IMAGE" -c "
import time, torch
a = torch.randn(4096, 4096, device='cuda', dtype=torch.float16); b = torch.randn_like(a)
for _ in range(20): a @ b
torch.cuda.synchronize(); t = time.time(); n = 0
while time.time() - t < $LOAD_SECONDS:
    for _ in range(20): a @ b
    torch.cuda.synchronize(); n += 20
print(f'{n * 2 * 4096**3 / (time.time() - t) / 1e12:.1f}')" >"$OUT/load-$label.txt" 2>&1 || true
  kill "$sampler" 2>/dev/null || true; wait "$sampler" 2>/dev/null || true
  local tflops clk pw
  tflops="$(tail -1 "$OUT/load-$label.txt")"
  clk="$(sort -t, -k1 -n "$OUT/samples-$label.csv" | awk -F, 'NF {a[NR]=$1} END {print a[int(NR*0.9)+0]}' | tr -d ' ')"
  pw="$(sort -t, -k2 -n "$OUT/samples-$label.csv" | awk -F, 'NF {a[NR]=$2} END {print a[int(NR*0.9)+0]}' | tr -d ' ')"
  record "load_$label" "${tflops} TFLOP/s, p90 clock ${clk} MHz, p90 power ${pw} W"
  LAST_CLK="${clk%.*}"
  [[ "$LAST_CLK" =~ ^[0-9]+$ ]] || LAST_CLK=""
}

ORIG_PL=""
restore_gpu() {
  nvidia-smi -i "$GPU" -rgc >>"$OUT/restore.txt" 2>&1 || true
  [[ -n "$ORIG_PL" ]] && nvidia-smi -i "$GPU" -pl "$ORIG_PL" >>"$OUT/restore.txt" 2>&1 || true
}

try_gpu() {
  guard try-gpu
  section "try-gpu on GPU $GPU"
  [[ -n "${VLLM_IMAGE:-}" ]] || { fail "VLLM_IMAGE is not set (needed for the load)"; return 0; }
  ORIG_PL="$(q power.limit)"
  local max min_pl
  max="$(q clocks.max.gr)"; min_pl="$(q power.min_limit)"
  [[ "$max" =~ ^[0-9]+ ]] || { fail "max graphics clock is '$max': clock control is not available"; return 0; }
  local lock="${LOCK_MHZ:-$(( ${max%.*} / 2 ))}"
  record original_power_limit "$ORIG_PL W"
  trap restore_gpu EXIT
  trap 'restore_gpu; exit 130' INT TERM

  load baseline

  if nvidia-smi -i "$GPU" -lgc "$lock,$lock" >"$OUT/lgc.txt" 2>&1; then
    pass "nvidia-smi -lgc $lock,$lock accepted on the host"
    load locked
    if [[ -z "$LAST_CLK" ]]; then fail "no clock samples during the locked load"
    elif (( LAST_CLK <= lock * 105 / 100 )); then pass "clock under load stays near the lock ($LAST_CLK <= $lock MHz + 5%)"
    else fail "clock under load is $LAST_CLK MHz despite the $lock MHz lock"; fi
  else
    fail "nvidia-smi -lgc refused: $(tr '\n' ' ' <"$OUT/lgc.txt")"
  fi
  nvidia-smi -i "$GPU" -rgc >"$OUT/rgc.txt" 2>&1 && pass "nvidia-smi -rgc accepted" || fail "nvidia-smi -rgc: $(tr '\n' ' ' <"$OUT/rgc.txt")"

  if nvidia-smi -i "$GPU" -pl "$min_pl" >"$OUT/pl.txt" 2>&1; then
    pass "nvidia-smi -pl $min_pl accepted (minimum limit)"
    load powercap
  else
    fail "nvidia-smi -pl refused: $(tr '\n' ' ' <"$OUT/pl.txt")"
  fi
  nvidia-smi -i "$GPU" -pl "$ORIG_PL" >"$OUT/pl-restore.txt" 2>&1 \
    && pass "power limit restored to $ORIG_PL W" || fail "restoring the power limit: $(tr '\n' ' ' <"$OUT/pl-restore.txt")"

  # Can a container do it? This is what the node agent would need (LC-022/LC-043).
  local caps
  for caps in "" "--cap-add SYS_ADMIN" "--privileged"; do
    # shellcheck disable=SC2086
    if docker run --rm --gpus "device=$GPU" $caps --entrypoint nvidia-smi "$VLLM_IMAGE" -lgc "$lock,$lock" \
        >"$OUT/container-lgc.txt" 2>&1; then
      record "container_lgc${caps:+ ($caps)}" accepted
    else
      record "container_lgc${caps:+ ($caps)}" "refused: $(tail -1 "$OUT/container-lgc.txt")"
    fi
    nvidia-smi -i "$GPU" -rgc >>"$OUT/restore.txt" 2>&1 || true
  done

  restore_gpu; trap - EXIT INT TERM
  record power_limit_after "$(q power.limit) W"
  [[ "$(q power.limit)" == "$ORIG_PL" ]] && pass "final power limit equals the original" || fail "final power limit differs from the original"
}

NETEM_ADDED=0
restore_net() {
  if (( NETEM_ADDED )); then
    nsenter -t "$ENGINE_PID" -n tc qdisc del dev eth0 root >>"$OUT/restore.txt" 2>&1 || true
    NETEM_ADDED=0
  fi
}

latency_ms() {
  local i
  for i in $(seq 10); do curl -s -o /dev/null -w '%{time_total}\n' --max-time 10 "$VLLM_URL/health" || echo 10; done \
    | sort -n | awk '{a[NR]=$1} END {printf "%.0f", a[int((NR+1)/2)] * 1000}'
}

try_net() {
  guard try-net
  section "try-net on $ENGINE_CONTAINER"
  case ",${LLMCHAOS_ALLOWED_TARGETS:-}," in
    *",vllm,"*|*",$ENGINE_CONTAINER,"*) ;;
    *) echo "refusing: neither 'vllm' nor '$ENGINE_CONTAINER' is in LLMCHAOS_ALLOWED_TARGETS" >&2; exit 2 ;;
  esac
  case "$VLLM_URL" in http://localhost:*|http://127.0.0.1:*) ;; *)
    echo "refusing: VLLM_URL must be on localhost for try-net" >&2; exit 2 ;; esac
  ENGINE_PID="$(docker inspect --format '{{.State.Pid}}' "$ENGINE_CONTAINER" 2>/dev/null || true)"
  [[ -n "$ENGINE_PID" && "$ENGINE_PID" != 0 ]] || { fail "engine container '$ENGINE_CONTAINER' is not running"; return 0; }
  nsenter -t "$ENGINE_PID" -n tc qdisc show dev eth0 >"$OUT/qdisc-before.txt" 2>&1 || true
  info "qdisc before: $(tr '\n' ' ' <"$OUT/qdisc-before.txt")"
  local base slow
  base="$(latency_ms)"; record latency_baseline "${base} ms (median of 10 GET /health)"

  trap restore_net EXIT
  trap 'restore_net; exit 130' INT TERM
  if nsenter -t "$ENGINE_PID" -n tc qdisc add dev eth0 root netem delay "${DELAY_MS}ms" >"$OUT/netem-add.txt" 2>&1; then
    NETEM_ADDED=1
    pass "netem delay ${DELAY_MS}ms added in the engine network namespace (host root + nsenter)"
    slow="$(latency_ms)"; record latency_with_netem "${slow} ms"
    if (( slow - base >= DELAY_MS * 8 / 10 )); then pass "latency rose by $(( slow - base )) ms (>= 80% of ${DELAY_MS} ms)"
    else fail "latency rose by only $(( slow - base )) ms"; fi
  else
    fail "tc netem refused: $(tr '\n' ' ' <"$OUT/netem-add.txt")"
  fi
  restore_net; trap - EXIT INT TERM
  nsenter -t "$ENGINE_PID" -n tc qdisc show dev eth0 >"$OUT/qdisc-after.txt" 2>&1 || true
  if diff -q "$OUT/qdisc-before.txt" "$OUT/qdisc-after.txt" >/dev/null; then pass "qdisc after equals qdisc before"
  else fail "qdisc after differs from before (see qdisc-before.txt / qdisc-after.txt)"; fi
}

main() {
  local mode="${1:-read}"
  case "$mode" in read|try-gpu|try-net) ;; *)
    sed -n '4,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
  esac
  mkdir -p "$OUT"
  echo "LC-007 node capability check, mode=$mode, output in $OUT" | tee "$OUT/summary.txt"
  case "$mode" in
    read) read_host; read_gpu; read_net; read_docker ;;
    try-gpu) try_gpu ;;
    try-net) try_net ;;
  esac
  echo
  if (( FAILED )); then echo "Some checks FAILED: see $OUT/summary.txt"; exit 1; fi
  echo "All checks passed. Copy findings.env into docs/spikes/LC-007-gpu-node-privileges.md."
}

main "$@"
