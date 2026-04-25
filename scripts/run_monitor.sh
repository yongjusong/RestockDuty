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

while IFS= read -r raw_line || [[ -n "${raw_line}" ]]; do
  line="${raw_line#"${raw_line%%[![:space:]]*}"}"
  if [[ -z "${line}" || "${line}" == \#* ]]; then
    continue
  fi

  key="${line%%=*}"
  value="${line#*=}"
  if [[ "${key}" == "${line}" ]]; then
    continue
  fi

  export "${key}=${value}"
done < "${ENV_FILE}"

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

restart_delay_seconds=5
quick_exit_threshold_seconds=10

while true; do
  started_at="$(date +%s)"
  if "${VENV_DIR}/bin/python" -m restock_monitor; then
    exit_code=0
  else
    exit_code=$?
  fi

  if [[ "${exit_code}" -eq 0 ]]; then
    exit 0
  fi

  runtime_seconds=$(( $(date +%s) - started_at ))
  echo "Scheduler exited with status ${exit_code} after ${runtime_seconds}s." >&2

  if (( runtime_seconds < quick_exit_threshold_seconds )); then
    echo "Startup failed too quickly. Skipping automatic restart to avoid a tight crash loop." >&2
    exit "${exit_code}"
  fi

  echo "Restarting scheduler in ${restart_delay_seconds}s..." >&2
  sleep "${restart_delay_seconds}"
done
