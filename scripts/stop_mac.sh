#!/usr/bin/env bash
# Stop FinAlly (macOS / Linux). Removes the container but keeps the
# "finally-data" volume, so portfolio data persists. Safe to run repeatedly.
#
#   To also delete all data:  docker volume rm finally-data
set -euo pipefail

CONTAINER="${FINALLY_CONTAINER:-finally}"

if ! command -v docker >/dev/null 2>&1; then
  echo "Error: docker is not installed or not on PATH." >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Error: the Docker daemon is not running." >&2
  exit 1
fi

if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
  docker rm -f "$CONTAINER" >/dev/null
  echo "Stopped and removed container '$CONTAINER' (data volume kept)."
else
  echo "Container '$CONTAINER' is not running; nothing to do."
fi
