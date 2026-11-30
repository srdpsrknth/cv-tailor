#!/bin/bash
# Start, stop, check or restart CV Tailor on macOS in the background, and open the web UI.
# The backend serves the web UI at /app/ (ADR 0031). Same actions as scripts/windows_gui.ps1.
#
#   scripts/mac_gui.sh [start|stop|status|restart|open] [--no-browser]
#
#   start     start the backend if it is not running, wait until it is healthy, open the browser
#   stop      stop the backend (only one started from this checkout)
#   status    say whether it is running; exits 0 unless the port is held by another program
#   restart   stop, then start
#   open      same as start (starts it when needed, then opens the browser)
#
# The project root is derived from this file's location, so the checkout can live anywhere.
# BACKEND_PORT comes from the environment or .env, exactly as in scripts/start.py. A backend
# started by scripts/start.py is recognised (and can be stopped here) because both run the same
# "uvicorn main:app --app-dir <checkout>/backend" command. See docs/SHORTCUTS.md.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
PYTHON="$PROJECT_ROOT/.venv/bin/python"
BACKEND_DIR="$PROJECT_ROOT/backend"
RUNTIME="$PROJECT_ROOT/.runtime"
LOGS="$RUNTIME/logs"
PID_FILE="$RUNTIME/mac_gui.pid"
LABEL="CV Tailor"

usage() {
    echo "Usage: $0 [start|stop|status|restart|open] [--no-browser]" >&2
}

action="start"
open_browser=1
for arg in "$@"; do
    case "$arg" in
        start|stop|status|restart|open) action="$arg" ;;
        --no-browser) open_browser=0 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

fail() {
    echo "$LABEL: $*" >&2
    exit 1
}

[ -x "$PYTHON" ] || fail "the Python environment is missing ($PYTHON). Set it up first: see docs/MAC_SETUP.md (python3.12 scripts/setup.py)."
command -v lsof >/dev/null 2>&1 || fail "lsof was not found, so the port cannot be checked."

# Read the port with the same dotenv semantics as scripts/start.py (a real environment variable wins).
PORT="$("$PYTHON" -c "import os,sys; from pathlib import Path; from dotenv import load_dotenv; load_dotenv(Path(sys.argv[1])/'.env'); print(int(os.getenv('BACKEND_PORT', '8000')))" "$PROJECT_ROOT")" \
    || fail "could not read BACKEND_PORT from .env (is it a number?)."
case "$PORT" in
    ''|*[!0-9]*) fail "BACKEND_PORT must be a number, got '$PORT'." ;;
esac
if [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    fail "BACKEND_PORT must be between 1 and 65535, got $PORT."
fi
BASE_URL="http://127.0.0.1:$PORT"
APP_URL="$BASE_URL/app/"

# PIDs listening on the port, one per line.
listener_pids() {
    lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | sort -u || true
}

# True when the PID is this checkout's backend (started here or by scripts/start.py).
is_ours() {
    local cmd
    cmd="$(ps -o command= -p "$1" 2>/dev/null || true)"
    case "$cmd" in
        *"-m uvicorn main:app"*"--app-dir $BACKEND_DIR"*) return 0 ;;
    esac
    return 1
}

pid_alive() {
    kill -0 "$1" 2>/dev/null
}

# Forget a pid file whose process is gone or no longer ours.
clear_stale_pid_file() {
    local recorded
    [ -f "$PID_FILE" ] || return 0
    recorded="$(tr -dc '0-9' <"$PID_FILE" 2>/dev/null || true)"
    if [ -z "$recorded" ] || ! pid_alive "$recorded" || ! is_ours "$recorded"; then
        rm -f "$PID_FILE"
        echo "Removed a stale pid file (${recorded:-empty})."
    fi
}

# Our backend PIDs: the listeners on the port plus a still-starting process we recorded.
# Prints one per line. Returns 1 (with a message) when another program holds the port.
our_pids() {
    local pid recorded found=""
    for pid in $(listener_pids); do
        if ! is_ours "$pid"; then
            echo "Port $PORT is in use by another program (PID $pid: $(ps -o command= -p "$pid" 2>/dev/null | cut -c1-80)). Stop it, or set BACKEND_PORT in .env." >&2
            return 1
        fi
        found="$found$pid"$'\n'
    done
    if [ -f "$PID_FILE" ]; then
        recorded="$(tr -dc '0-9' <"$PID_FILE" 2>/dev/null || true)"
        if [ -n "$recorded" ] && pid_alive "$recorded" && is_ours "$recorded"; then
            found="$found$recorded"$'\n'
        fi
    fi
    printf '%s' "$found" | sed '/^$/d' | sort -u
}

do_status() {
    local pids
    clear_stale_pid_file
    pids="$(our_pids)" || exit 1
    if [ -n "$pids" ]; then
        echo "$LABEL is running: $APP_URL (PID $(echo "$pids" | tr '\n' ' ' | sed 's/ $//'))"
    else
        echo "$LABEL is stopped."
    fi
}

do_stop() {
    local pids pid waited=0
    clear_stale_pid_file
    pids="$(our_pids)" || exit 1
    if [ -z "$pids" ]; then
        echo "$LABEL is already stopped."
        return 0
    fi
    for pid in $pids; do kill "$pid" 2>/dev/null || true; done
    while [ "$waited" -lt 20 ]; do
        if [ -z "$(listener_pids)" ] && ! pid_alive "$(echo "$pids" | head -n 1)"; then
            break
        fi
        sleep 0.5
        waited=$((waited + 1))
    done
    for pid in $pids; do
        if pid_alive "$pid"; then kill -9 "$pid" 2>/dev/null || true; fi
    done
    rm -f "$PID_FILE"
    # scripts/start.py keeps its own record; once the backend is gone that record is stale.
    rm -f "$RUNTIME/services.json"
    echo "$LABEL stopped."
}

do_start() {
    local pids started_pid="" attempt body ready=0
    clear_stale_pid_file
    pids="$(our_pids)" || exit 1
    if [ -n "$pids" ]; then
        echo "$LABEL is already running: $APP_URL"
        if [ "$open_browser" -eq 1 ]; then open "$APP_URL"; fi
        return 0
    fi
    [ -f "$PROJECT_ROOT/web/dist/index.html" ] \
        || fail "the web UI build (web/dist) is missing. Restore it with: git checkout -- web/dist"
    mkdir -p "$LOGS"
    cd "$PROJECT_ROOT"
    # Detach, so closing the terminal (or a .command window) leaves CV Tailor running.
    nohup "$PYTHON" -m uvicorn main:app --app-dir "$BACKEND_DIR" --host 127.0.0.1 --port "$PORT" \
        >"$LOGS/web.stdout.log" 2>"$LOGS/web.stderr.log" </dev/null &
    started_pid=$!
    disown "$started_pid" 2>/dev/null || true
    echo "$started_pid" >"$PID_FILE"

    for attempt in $(seq 1 60); do
        body="$(curl -fsS --max-time 2 "$BASE_URL/health" 2>/dev/null || true)"
        case "$body" in
            *'"status":"ok"'*|*'"status": "ok"'*) ready=1; break ;;
        esac
        if ! pid_alive "$started_pid"; then break; fi
        sleep 0.5
    done
    if [ "$ready" -ne 1 ]; then
        if pid_alive "$started_pid"; then kill "$started_pid" 2>/dev/null || true; fi
        rm -f "$PID_FILE"
        echo "Last lines of $LOGS/web.stderr.log:" >&2
        tail -n 8 "$LOGS/web.stderr.log" >&2 2>/dev/null || true
        fail "the backend did not become ready. See $LOGS/web.stderr.log and web.stdout.log."
    fi
    if [ "$open_browser" -eq 1 ]; then open "$APP_URL"; fi
    echo "$LABEL ready: $APP_URL"
}

case "$action" in
    status) do_status ;;
    stop) do_stop ;;
    restart) do_stop; do_start ;;
    start|open) do_start ;;
esac
