#!/bin/bash
# Build the web app and start the server in one command.
#
#   ./scripts/start.sh            # build, then serve on http://localhost:8000
#   ./scripts/start.sh --dev      # same, and the backend restarts by itself when Python files change
#   PORT=8001 ./scripts/start.sh  # another port
#   CT_ENV_BIN=~/miniconda3/envs/ct/bin ./scripts/start.sh  # conda installed somewhere else
#
# If an older copy of this app's server is still running on the port, it is stopped first.
# Anything else on the port is left alone (the script stops with a message instead).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${PORT:-8000}"
PY="${CT_ENV_BIN:-/opt/miniconda3/envs/ct/bin}"  # bin folder of the conda env `ct`

echo "1/3 Building the web app…"
(cd "$ROOT/web" && npm run build --silent)

echo "2/3 Checking port ${PORT}…"
runs() { ps -ww -p "$1" -o command= 2>/dev/null | grep -q "$2"; }  # does the command of this pid contain the text?
for pid in $(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true); do
  # with --dev two processes listen: the reloader and its child. Stopping the first also stops the second.
  kill -0 "$pid" 2>/dev/null || continue
  parent="$(ps -p "$pid" -o ppid= 2>/dev/null | tr -d ' ' || true)"
  if runs "$pid" "backend.app.main" || { runs "$pid" "multiprocessing" && runs "${parent:-0}" "backend.app.main"; }; then
    echo "    stopping the old server (pid $pid)"
    kill "$pid" 2>/dev/null || true
    for _ in {1..30}; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done  # it also stops a running scan
    if kill -0 "$pid" 2>/dev/null; then
      echo "    the old server (pid $pid) does not stop; please close it and try again"
      exit 1
    fi
  elif kill -0 "$pid" 2>/dev/null; then
    echo "    port $PORT is used by another program: $(ps -p "$pid" -o command= | cut -c1-80)"
    echo "    stop it, or run with another port: PORT=8001 ./scripts/start.sh"
    exit 1
  fi
done

RELOAD=()
[[ "${1:-}" == "--dev" ]] && RELOAD=(--reload --reload-dir "$ROOT/backend")

echo "3/3 Starting the server: http://localhost:${PORT}  (Ctrl+C to stop)"
cd "$ROOT"
exec "$PY/uvicorn" backend.app.main:app --port "$PORT" --timeout-graceful-shutdown 5 "${RELOAD[@]+"${RELOAD[@]}"}"
