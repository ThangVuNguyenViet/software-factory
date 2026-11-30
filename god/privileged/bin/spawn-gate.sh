#!/bin/sh
# Resource-only CPU & Memory gate before spawning a worker (no fixed worker-count cap).
# Usage: ./bin/spawn-gate.sh [local|<ssh-host>]
# Exit 0 (ALLOW) when >= 10% RAM free and >= 10% CPU idle; exit 1 (HOLD) otherwise.
set -eu

TARGET="${1:-local}"
MIN_MEM_FREE_PCT="${MIN_MEM_FREE_PCT:-10}"
MIN_CPU_IDLE_PCT="${MIN_CPU_IDLE_PCT:-10}"
MIN_DISK_FREE_GB="${MIN_DISK_FREE_GB:-12}"

if [ "$TARGET" = "local" ]; then
  mem_free=$(memory_pressure 2>/dev/null | awk -F': ' '/System-wide memory free percentage/{gsub(/%/,"",$2); print int($2); exit}')
  mem_free=${mem_free:-0}
  cpu_idle=$(top -l 2 -n 0 2>/dev/null | awk -F'[:,%]' '/CPU usage/{for(i=1;i<=NF;i++) if($i ~ /idle/){gsub(/[^0-9.]/,"",$(i-1)); val=int($(i-1))}} END{print val+0}')
  cpu_idle=${cpu_idle:-0}
else
  stats=$(ssh -o ConnectTimeout=5 -o BatchMode=yes "$TARGET" \
    "awk '/MemTotal:/{t=\$2} /MemAvailable:/{a=\$2} END{printf \"%.0f\n\", (a/t)*100}' /proc/meminfo; vmstat 1 2 | tail -1 | awk '{print int(\$15)}'" 2>/dev/null) || {
    echo "HOLD target=$TARGET unreachable"
    exit 1
  }
  mem_free=$(printf '%s\n' "$stats" | sed -n '1p')
  cpu_idle=$(printf '%s\n' "$stats" | sed -n '2p')
fi

mem_ok=$(awk -v f="$mem_free" -v min="$MIN_MEM_FREE_PCT" 'BEGIN{print (f >= min) ? 1 : 0}')
cpu_ok=$(awk -v c="$cpu_idle" -v min="$MIN_CPU_IDLE_PCT" 'BEGIN{print (c >= min) ? 1 : 0}')

disk_free_gb=999
if [ "$TARGET" = "local" ]; then
  disk_free_gb=$(df -k /System/Volumes/Data 2>/dev/null | awk 'NR==2{print int($4/1048576)}')
  disk_free_gb=${disk_free_gb:-0}
fi
disk_ok=$(awk -v f="$disk_free_gb" -v min="$MIN_DISK_FREE_GB" 'BEGIN{print (f >= min) ? 1 : 0}')
if [ "$disk_ok" != "1" ]; then
  echo "HOLD target=${TARGET} disk_free=${disk_free_gb}GB (min ${MIN_DISK_FREE_GB}GB)"
  exit 1
fi

if [ "$mem_ok" = "1" ] && [ "$cpu_ok" = "1" ]; then
  echo "ALLOW target=${TARGET} mem_free=${mem_free}% (min ${MIN_MEM_FREE_PCT}%) cpu_idle=${cpu_idle}% (min ${MIN_CPU_IDLE_PCT}%)"
  exit 0
else
  echo "HOLD target=${TARGET} mem_free=${mem_free}% (min ${MIN_MEM_FREE_PCT}%) cpu_idle=${cpu_idle}% (min ${MIN_CPU_IDLE_PCT}%)"
  exit 1
fi
