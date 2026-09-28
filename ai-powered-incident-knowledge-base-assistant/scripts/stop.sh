#!/usr/bin/env bash
# Stop the processes started by scripts/start.sh
cd "$(dirname "$0")/.."
for svc in web api; do
  f="storage/logs/$svc.pid"
  if [ -f "$f" ]; then
    pid=$(cat "$f")
    kill "$pid" 2>/dev/null && echo "stopped $svc (pid $pid)" || echo "$svc was not running"
    rm -f "$f"
  fi
done
