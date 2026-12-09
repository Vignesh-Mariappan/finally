#!/usr/bin/env bash
# Start FinAlly in Docker (macOS / Linux).
#
#   scripts/start_mac.sh            build the image if missing, (re)start the container
#   scripts/start_mac.sh --build    force an image rebuild first
#   scripts/start_mac.sh --no-open  don't open the browser
#
# Idempotent: an existing "finally" container is replaced. Data lives in the
# "finally-data" volume and survives restarts.
set -euo pipefail

IMAGE="${FINALLY_IMAGE:-finally}"
CONTAINER="${FINALLY_CONTAINER:-finally}"
VOLUME="${FINALLY_VOLUME:-finally-data}"
PORT="${FINALLY_PORT:-8000}"

BUILD=0
OPEN=1
for arg in "$@"; do
  case "$arg" in
    --build) BUILD=1 ;;
    --no-open) OPEN=0 ;;
    -h|--help)
      sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $arg (use --build, --no-open, --help)" >&2
      exit 2
      ;;
  esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v docker >/dev/null 2>&1; then
  echo "Error: docker is not installed or not on PATH." >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Error: the Docker daemon is not running. Start Docker Desktop and retry." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  if [[ -f .env.example ]]; then
    cp .env.example .env
    echo "Warning: .env was missing; created it from .env.example."
    echo "         Set OPENROUTER_API_KEY in .env to enable the AI assistant."
  else
    : > .env
    echo "Warning: .env was missing; created an empty one (AI chat will be unavailable)."
  fi
fi

if [[ "$BUILD" -eq 1 ]] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Building image '$IMAGE'..."
  docker build -t "$IMAGE" "$ROOT"
fi

if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
  echo "Replacing existing container '$CONTAINER'..."
  docker rm -f "$CONTAINER" >/dev/null
fi

# Optional extra CA bundle (e.g. a TLS-inspecting proxy's root CA) for outbound
# HTTPS from the container. Taken from the shell environment, else from .env.
CA_ARGS=()
EXTRA_CA="${FINALLY_EXTRA_CA_CERT:-}"
if [[ -z "$EXTRA_CA" ]]; then
  EXTRA_CA="$(sed -n 's/^[[:space:]]*FINALLY_EXTRA_CA_CERT=//p' .env | tail -n 1 | tr -d '\r')"
  EXTRA_CA="${EXTRA_CA%\"}"; EXTRA_CA="${EXTRA_CA#\"}"
fi
if [[ -n "$EXTRA_CA" ]]; then
  EXTRA_CA="${EXTRA_CA/#\~/$HOME}"
  if [[ -f "$EXTRA_CA" ]]; then
    EXTRA_CA="$(cd "$(dirname "$EXTRA_CA")" && pwd)/$(basename "$EXTRA_CA")"
    CA_ARGS=(-v "${EXTRA_CA}:/etc/finally/extra-ca.pem:ro" -e "FINALLY_EXTRA_CA_CERT=/etc/finally/extra-ca.pem")
    echo "Trusting extra CA certificate(s) from $EXTRA_CA"
  else
    echo "Warning: FINALLY_EXTRA_CA_CERT=$EXTRA_CA not found; ignoring." >&2
    CA_ARGS=(-e "FINALLY_EXTRA_CA_CERT=")
  fi
fi

echo "Starting container '$CONTAINER'..."
docker run -d \
  --name "$CONTAINER" \
  -p "${PORT}:8000" \
  -v "${VOLUME}:/app/db" \
  --env-file .env \
  ${CA_ARGS[@]+"${CA_ARGS[@]}"} \
  --restart unless-stopped \
  "$IMAGE" >/dev/null

URL="http://localhost:${PORT}"
printf "Waiting for the app to become healthy"
healthy=0
for _ in $(seq 1 60); do
  if curl -fsS "${URL}/api/health" >/dev/null 2>&1; then
    healthy=1
    break
  fi
  if [[ "$(docker container inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" != "true" ]]; then
    break
  fi
  printf "."
  sleep 1
done
echo

if [[ "$healthy" -ne 1 ]]; then
  echo "Error: the app did not become healthy. Recent logs:" >&2
  docker logs --tail 50 "$CONTAINER" >&2 || true
  exit 1
fi

echo "FinAlly is running at ${URL}"
echo "Logs: docker logs -f ${CONTAINER}    Stop: scripts/stop_mac.sh"

if [[ "$OPEN" -eq 1 ]]; then
  if command -v open >/dev/null 2>&1; then
    open "$URL" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 || true
  fi
fi
