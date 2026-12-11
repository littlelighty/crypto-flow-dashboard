#!/usr/bin/env bash
set -uo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)" || exit 1
PY="$ROOT/.venv/bin/python"
LOG_DIR="$ROOT/logs"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export TZ=Asia/Taipei

mkdir -p -- "$LOG_DIR" || exit 1
DAY="$(date +%F)" || exit 1
exec >>"$LOG_DIR/$DAY.log" 2>&1
cd -- "$ROOT" || exit 1

exec 9>>"$LOG_DIR/daily_update.lock"
if ! "$PY" -c '
import sys
from flowdash.lock import LockBusy, acquire

try:
    acquire(9)
except LockBusy as exc:
    sys.exit(str(exc))
'; then
    exit 1
fi

printf '\n[%s] daily update started\n' "$(date '+%F %T %Z')"
find "$LOG_DIR" -maxdepth 1 -type f -name '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].log' -mtime +29 -delete ||
    printf 'Could not remove expired logs\n'

platform="$(uname -s)"
if [[ "$platform" == "Darwin" ]]; then
    # macOS can start a routine before DNS is available after wake.
    "$PY" - <<'PYDNS' || printf 'DNS readiness timed out; running source-level checks\n'
import subprocess
import sys
import time

deadline = time.monotonic() + 30
probe = [sys.executable, "-c", "import socket; socket.getaddrinfo('farside.co.uk', 443)"]
while (remaining := deadline - time.monotonic()) > 0:
    try:
        if subprocess.run(probe, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=min(remaining, 4)).returncode == 0:
            sys.exit(0)
    except subprocess.TimeoutExpired:
        pass
    time.sleep(max(0, min(2, deadline - time.monotonic())))
sys.exit(1)
PYDNS
fi

update_rc=0
"$PY" -m flowdash update || update_rc=$?
build_rc=0
"$PY" -m flowdash build || build_rc=$?

printf '[%s] update=%d build=%d\n' "$(date '+%F %T %Z')" "$update_rc" "$build_rc"
if (( update_rc != 0 || build_rc != 0 )); then
    if [[ "$platform" == "Darwin" ]] && command -v osascript >/dev/null 2>&1; then
        osascript -e 'display notification "請查看 logs 與更新狀態。" with title "Crypto Capital Flow 更新未完成"' ||
            printf 'Desktop notification failed\n'
    fi
    exit 1
fi
