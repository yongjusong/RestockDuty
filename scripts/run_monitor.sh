#!/bin/zsh
# Title: Monitor launcher
# Version: 0.1.0
# Note: Starts Docker Compose, waits for changedetection.io, and runs the Python scheduler with the local virtual environment.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOG_DIR="${PROJECT_ROOT}/logs"
VENV_DIR="${PROJECT_ROOT}/.venv"
ENV_FILE="${PROJECT_ROOT}/.env"

export PATH="/opt/homebrew/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin:${PATH}"

mkdir -p "${PROJECT_ROOT}/data/changedetection" "${PROJECT_ROOT}/data/state" "${LOG_DIR}"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "Missing ${ENV_FILE}. Copy .env.example to .env first." >&2
  exit 1
fi

set -a
source "${ENV_FILE}"
set +a

if [[ -z "${CHD_API_KEY:-}" ]]; then
  echo "CHD_API_KEY is empty in ${ENV_FILE}. Start changedetection.io once, copy the API key from Settings -> API, then rerun." >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "docker is not available in PATH. Install Docker Desktop and rerun." >&2
  exit 1
fi

if [[ -d "/Applications/Docker.app" ]]; then
  open -ga Docker || true
fi

startup_timeout="${CHD_STARTUP_TIMEOUT_SECONDS:-180}"
deadline=$((SECONDS + startup_timeout))

until docker info >/dev/null 2>&1; do
  if (( SECONDS >= deadline )); then
    echo "Docker did not become ready within ${startup_timeout} seconds." >&2
    exit 1
  fi
  sleep 2
done

docker compose --project-directory "${PROJECT_ROOT}" up -d

if [[ ! -d "${VENV_DIR}" ]]; then
  "${PROJECT_ROOT}/scripts/setup_venv.sh"
fi

export PYTHONPATH="${PROJECT_ROOT}/src"
exec "${VENV_DIR}/bin/python" -m restock_monitor
