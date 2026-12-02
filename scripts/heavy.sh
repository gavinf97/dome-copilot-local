#!/usr/bin/env bash
# Runs one heavy command at a time on this computer, with a memory limit, so that builds and tests
# of several repositories cannot use up the memory together and freeze it. The lock is the one that
# DOME Registry v3 uses, so the two take turns.
# Usage: scripts/heavy.sh .venv/bin/python -m pytest
#        HEAVY_MAX=2G HEAVY_FREE_MB=2500 scripts/heavy.sh .venv/bin/pip install -e '.[dev]'
set -uo pipefail
[ $# -gt 0 ] || { echo "usage: scripts/heavy.sh command..." >&2; exit 2; }
max="${HEAVY_MAX:-3G}"
need="${HEAVY_FREE_MB:-3000}"
lock="${XDG_RUNTIME_DIR:-/tmp}/dome-heavy.lock"

exec 9>>"$lock"
flock -w 1500 9 || { echo "heavy: another heavy command is still running" >&2; exit 75; }

free_mb() { awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo; }
for _ in $(seq 60); do
  [ "$(free_mb)" -ge "$need" ] && break
  sleep 5
done
if [ "$(free_mb)" -lt "$need" ]; then
  echo "heavy: only $(free_mb) MB are free and $need MB are needed, so this did not run" >&2
  exit 75
fi

export NODE_OPTIONS="${NODE_OPTIONS:---max-old-space-size=2048}" NG_BUILD_MAX_WORKERS=2 VITEST_MAX_WORKERS=2
# 9>&- keeps the lock from living on in anything the command leaves running.
exec_in_scope() {
  systemd-run --user --scope --quiet -p "MemoryMax=$max" -p MemorySwapMax=0 nice -n 10 "$@" 9>&-
}
exec_in_scope "$@"
