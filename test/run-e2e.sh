#!/usr/bin/env bash
# Run the FinAlly E2E suite.
#
#   ./test/run-e2e.sh docker [playwright args]   # build image, run app + Playwright in compose (default)
#   ./test/run-e2e.sh local  [playwright args]   # start uvicorn on a fresh temp DB, run Playwright on the host
#   ./test/run-e2e.sh remote [playwright args]   # run against an already running app at $BASE_URL
#
# Reports: test/playwright-report/index.html, traces in test/test-results/.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
MODE="${1:-docker}"
[[ $# -gt 0 ]] && shift

ensure_node_modules() {
  if [[ ! -d "$HERE/node_modules/@playwright/test" ]]; then
    (cd "$HERE" && npm ci --no-audit --no-fund)
  fi
  (cd "$HERE" && npx playwright install chromium >/dev/null)
}

case "$MODE" in
  docker)
    COMPOSE=(docker compose -f "$HERE/docker-compose.test.yml")
    "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
    set +e
    PW_ARGS="$*" "${COMPOSE[@]}" up --build --abort-on-container-exit --exit-code-from playwright
    status=$?
    set -e
    if [[ $status -ne 0 ]]; then
      echo "---- app logs (last 80 lines) ----"
      "${COMPOSE[@]}" logs --no-color --tail 80 app || true
    fi
    "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
    exit $status
    ;;

  local)
    PORT="${E2E_PORT:-8000}"
    TMP="$(mktemp -d "${TMPDIR:-/tmp}/finally-e2e.XXXXXX")"
    STATIC="${FINALLY_STATIC_DIR:-$ROOT/frontend/out}"
    [[ -f "$STATIC/index.html" ]] || { echo "No frontend build at $STATIC (run: cd frontend && npm run build)"; exit 2; }
    ensure_node_modules
    echo "Starting backend on :$PORT (DB $TMP/e2e.db, static $STATIC)"
    (
      cd "$ROOT/backend"
      LLM_MOCK=true MASSIVE_API_KEY= SNAPSHOT_INTERVAL_SECONDS=2 \
      FINALLY_DB_PATH="$TMP/e2e.db" FINALLY_STATIC_DIR="$STATIC" \
        exec uv run uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
    ) >"$TMP/server.log" 2>&1 &
    SERVER_PID=$!
    cleanup() {
      local status=$?
      kill "$SERVER_PID" 2>/dev/null || true
      wait "$SERVER_PID" 2>/dev/null || true
      echo "server log: $TMP/server.log"
      exit "$status"
    }
    trap cleanup EXIT
    for _ in $(seq 1 60); do
      curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break
      kill -0 $SERVER_PID 2>/dev/null || { cat "$TMP/server.log"; exit 1; }
      sleep 0.5
    done
    curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null || { cat "$TMP/server.log"; exit 1; }
    cd "$HERE" && BASE_URL="http://127.0.0.1:$PORT" npx playwright test "$@"
    ;;

  remote)
    ensure_node_modules
    cd "$HERE" && BASE_URL="${BASE_URL:-http://localhost:8000}" npx playwright test "$@"
    ;;

  *)
    echo "usage: $0 [docker|local|remote] [playwright args]"; exit 2 ;;
esac
