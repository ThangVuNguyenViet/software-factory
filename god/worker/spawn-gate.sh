#!/bin/sh
# Resource-only gate before spawning a worker: RAM and CPU holds, plus a disk check (a full disk kills workers).
# No worker-count or launch-rate cap (owner 2026-12-03).
# Usage: ./bin/spawn-gate.sh [local|<ssh-host>]
# Local: ALLOW while memory used <= MAX_MEM_USED_GB (default 18 GB, the whole machine: owner 2026-12-04; was 17, item 177) and CPU idle >= 10%.
#   Memory used is what Activity Monitor shows: app memory + wired + compressed (vm_stat), in GB of 1024^3 bytes.
# Remote: ALLOW while >= MIN_MEM_FREE_PCT RAM available and CPU idle >= 10%.
# Disk (local): HOLD below MIN_DISK_FREE_GB free, default 6 GB (owner 2026-12-03, item 182; was 12 GB).
# Tests: VM_STAT_OUTPUT, CPU_IDLE_PCT_OVERRIDE and DISK_FREE_GB_OVERRIDE replace the vm_stat, top and df readings.
# Exit 0 (ALLOW) or 1 (HOLD).
set -eu

TARGET="${1:-local}"
MAX_MEM_USED_GB="${MAX_MEM_USED_GB:-18}"
MIN_MEM_FREE_PCT="${MIN_MEM_FREE_PCT:-10}"
MIN_CPU_IDLE_PCT="${MIN_CPU_IDLE_PCT:-10}"
MIN_DISK_FREE_GB="${MIN_DISK_FREE_GB:-6}"

if [ "$TARGET" = "local" ]; then
  # VM_STAT_OUTPUT lets the tests feed a fixed vm_stat.
  vmstat_out="${VM_STAT_OUTPUT:-$(vm_stat 2>/dev/null || true)}"
  mem_used=$(printf '%s\n' "$vmstat_out" | awk '
    /page size of/ { for (i = 1; i <= NF; i++) if ($i == "of") ps = $(i + 1) }
    { v = $NF; gsub(/\./, "", v) }
    /^Anonymous pages:/ { anon = v }
    /^Pages purgeable:/ { purg = v }
    /^Pages wired down:/ { wired = v }
    /^Pages occupied by compressor:/ { comp = v }
    END { if (ps == "" || anon == "") { print "unknown"; exit } printf "%.1f\n", (anon - purg + wired + comp) * ps / 1073741824 }')
  mem_note="mem_used=${mem_used}GB (max ${MAX_MEM_USED_GB}GB)"
  if [ "$mem_used" = "unknown" ]; then mem_ok=0
  else mem_ok=$(awk -v u="$mem_used" -v max="$MAX_MEM_USED_GB" 'BEGIN{print (u <= max) ? 1 : 0}'); fi
  cpu_idle=${CPU_IDLE_PCT_OVERRIDE:-$(top -l 2 -n 0 2>/dev/null | awk -F'[:,%]' '/CPU usage/{for(i=1;i<=NF;i++) if($i ~ /idle/){gsub(/[^0-9.]/,"",$(i-1)); val=int($(i-1))}} END{print val+0}')}
  cpu_idle=${cpu_idle:-0}
else
  stats=$(ssh -o ConnectTimeout=5 -o BatchMode=yes "$TARGET" \
    "awk '/MemTotal:/{t=\$2} /MemAvailable:/{a=\$2} END{printf \"%.0f\n\", (a/t)*100}' /proc/meminfo; vmstat 1 2 | tail -1 | awk '{print int(\$15)}'" 2>/dev/null) || {
    echo "HOLD target=$TARGET unreachable"
    exit 1
  }
  mem_free=$(printf '%s\n' "$stats" | sed -n '1p')
  cpu_idle=$(printf '%s\n' "$stats" | sed -n '2p')
  mem_note="mem_free=${mem_free}% (min ${MIN_MEM_FREE_PCT}%)"
  mem_ok=$(awk -v f="$mem_free" -v min="$MIN_MEM_FREE_PCT" 'BEGIN{print (f >= min) ? 1 : 0}')
fi

cpu_ok=$(awk -v c="$cpu_idle" -v min="$MIN_CPU_IDLE_PCT" 'BEGIN{print (c >= min) ? 1 : 0}')

disk_free_gb=999
if [ "$TARGET" = "local" ]; then
  disk_free_gb=${DISK_FREE_GB_OVERRIDE:-$(df -k /System/Volumes/Data 2>/dev/null | awk 'NR==2{print int($4/1048576)}')}
  disk_free_gb=${disk_free_gb:-0}
fi
disk_ok=$(awk -v f="$disk_free_gb" -v min="$MIN_DISK_FREE_GB" 'BEGIN{print (f >= min) ? 1 : 0}')
if [ "$disk_ok" != "1" ]; then
  echo "HOLD target=${TARGET} disk_free=${disk_free_gb}GB (min ${MIN_DISK_FREE_GB}GB)"
  exit 1
fi

if [ "$mem_ok" = "1" ] && [ "$cpu_ok" = "1" ]; then
  echo "ALLOW target=${TARGET} ${mem_note} cpu_idle=${cpu_idle}% (min ${MIN_CPU_IDLE_PCT}%)"
  exit 0
else
  echo "HOLD target=${TARGET} ${mem_note} cpu_idle=${cpu_idle}% (min ${MIN_CPU_IDLE_PCT}%)"
  exit 1
fi
