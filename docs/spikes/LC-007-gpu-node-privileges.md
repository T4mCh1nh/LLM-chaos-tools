# Spike LC-007: GPU control and node privileges

- Card: [LC-007](../09-backlog.md#lc-007-spike-gpu-control-node-privileges) · Owner: R4 · Started: 2026-12-14 · Time box: 1 day on the GPU box
- Status: **script and decision rules ready, run on GPU box A pending.** The Go/No-go below is provisional until [Results](#results) are filled in.
- Tool: [`scripts/node_caps_check.sh`](../../scripts/node_caps_check.sh)

## Questions

1. Does the GPU accept `nvidia-smi -lgc` / `-rgc` (lock and reset graphics clocks) and `-pl` (power limit), and does the lock actually slow a load down?
2. Which permissions does that need: host root only, or can a container do it, and with which capabilities?
3. Does `tc netem` work in the vLLM container's network namespace, and is the original qdisc restored exactly?
4. Which capabilities does the node agent container need (`SYS_ADMIN`, `NET_ADMIN`, host PID)?
5. Go or No-go for `gpu.throttle` (LC-043) and `infra.network` (LC-041)?

## What is known before the run

| Topic | What we expect | Source, and how the run confirms it |
|---|---|---|
| `-lgc`, `-rgc`, `-pl` | All three are documented `nvidia-smi` options. Changing clocks or power limits needs root, and the support varies by GPU family and by board (laptop GPUs often report the power limit as `N/A`). | `nvidia-smi -h` is saved as `nvidia-smi-help.txt`; the supported clocks and power range as `nvidia-smi-clocks-power.txt`. `try-gpu` tries each option and records the error text when refused. |
| Persistence | Clock locks and power limits do not survive a driver reload or a reboot. Recovery must still reset them explicitly. | `try-gpu` resets with `-rgc` and the original `-pl` value, and checks the final limit. |
| Default container capabilities | Docker drops `SYS_ADMIN` and `NET_ADMIN` by default, so a plain container can neither change GPU clocks (expected) nor add a qdisc. | [Docker run reference: runtime privilege and Linux capabilities](https://docs.docker.com/engine/containers/run/#runtime-privilege-and-linux-capabilities). `try-gpu` tries `-lgc` from a container with no extra capability, with `SYS_ADMIN`, and `--privileged`. |
| netem | `tc qdisc ... netem` needs the `sch_netem` kernel module and `CAP_NET_ADMIN` in the target network namespace. Delay on the container's `eth0` applies to egress, which includes the responses sent back through a published port. | [tc-netem(8)](https://man7.org/linux/man-pages/man8/tc-netem.8.html). `read` checks the module; `try-net` adds and removes a delay with `nsenter -t <engine pid> -n tc ...` and measures `GET /health`. |
| Rented GPUs | Container-style rentals usually give no host root, so both faults are expected to be No-go there (RK-02). | `read` records `root` and `in_container`. |

Observation from the Windows dev laptop (RTX 3060 Laptop GPU, driver 621.47), `read` mode only: `nvidia-smi` lists `-lgc`, `-rgc`, `-pl` and `-lmc`, the current power limit is `N/A` while the range is 1 to 85 W, and there is no `tc`, `nsenter` or netem. The laptop is not a target for these faults; it only shows that the script degrades to clear FAIL lines instead of crashing.

## Procedure (human, on GPU box A)

```bash
make stack-up                                   # the engine container is llmchaos-lab-vllm-1
scripts/node_caps_check.sh read                 # read-only; run it as your normal user, then with sudo -E

# Privileged trials: they change host state and restore it on exit (also on Ctrl-C).
# Stop other GPU work first: try-gpu runs a 20 s fp16 matmul load three times.
sudo -E LLMCHAOS_LAB_MODE=1 scripts/node_caps_check.sh try-gpu
sudo -E LLMCHAOS_LAB_MODE=1 scripts/node_caps_check.sh try-net

nvidia-smi -q -d CLOCK,POWER | grep -iE 'lock|limit'   # confirm nothing is left locked
```

Each run writes `summary.txt`, `findings.env` and the raw outputs to `runs/lc-007/<UTC time>/` (git-ignored). Commit the three `findings.env` files into `docs/spikes/LC-007-gpu-node-privileges/results/` and fill in the tables below.

What the trials do:

| Mode | Steps | Passes when |
|---|---|---|
| `try-gpu` | baseline load → `-lgc L,L` (L = half the max graphics clock) → load → `-rgc` → `-pl <min limit>` → load → restore the original limit → try `-lgc` from a container (no caps, `SYS_ADMIN`, `--privileged`), resetting after each | every command is accepted, the p90 clock under the locked load is ≤ L + 5 %, and the final power limit equals the original |
| `try-net` | median of 10 `GET /health` → `nsenter ... tc qdisc add dev eth0 root netem delay 100ms` → measure again → delete → compare `tc qdisc show` before and after | the add succeeds, the median rises by ≥ 80 ms, and the qdisc after equals the qdisc before |

## Decision rules

- **LC-043 `gpu.throttle` is Go** when `-lgc` is accepted, the locked load runs at the locked clock, and `-rgc` restores it. A working `-pl` adds the power-limit variant; `-pl` alone (no `-lgc`) is a Go for the power-limit variant only. Otherwise **No-go**: drop LC-043 and keep `gpu.compute_hog` (LC-022) as the GPU latency fault.
- **LC-041 `infra.network` is Go** when `sch_netem` is available, the delay is added through `nsenter` and measured, and the qdisc is restored exactly. Otherwise **No-go**: keep `api.latency` in the proxy (LC-016) as the latency fault and drop `infra.network`.
- In both cases, if the faults only work as host root and not from a container, the node agent runs as a host process (systemd unit) on the lab box instead of a container, and LC-040 records that.

## Results

To be filled in from GPU box A.

| Item | Value |
|---|---|
| Date, operator | TBD |
| GPU, driver | TBD |
| Root on the host | TBD |
| `-lgc` / `-rgc` on the host | TBD |
| Locked load: TFLOP/s and p90 clock vs baseline | TBD |
| `-pl` range and power-capped load | TBD |
| `-lgc` from a container: none / `SYS_ADMIN` / `--privileged` | TBD |
| `sch_netem`, `tc`, `nsenter` on the host | TBD |
| Engine container: `tc` / `nsenter` inside the image | TBD |
| netem delay measured, qdisc restored | TBD |

## Recommendation (provisional)

| Card | Verdict | Condition |
|---|---|---|
| LC-043 `gpu.throttle` | **pending** | Go if the `try-gpu` lock checks pass on box A |
| LC-041 `infra.network` | **pending** | Go if the `try-net` checks pass on box A |

Node agent privileges to request in LC-022 / LC-040, to be narrowed by the results: host PID namespace (process faults and `nsenter` into the engine), `CAP_NET_ADMIN` and `CAP_SYS_ADMIN` (`setns` into another network namespace, and `nvidia-smi` clock control if a container can do it at all), and the GPU device. If the container trials show that only `--privileged` works, prefer the host-process option above over a privileged container.

## Open issues

- Box B (2 GPUs) may have different boards; rerun `read` and `try-gpu` there before LC-042.
- Whether `-lgc` still works under k3s with the NVIDIA device plugin is checked in LC-040, not here.
