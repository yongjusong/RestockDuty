#!/bin/zsh
# Title: launchd installer
# Version: 0.1.0
# Note: Renders the LaunchAgent template with the current project path and loads it into the user launchd session.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
TEMPLATE="${PROJECT_ROOT}/launchd/com.yongju.restockduty.monitor.plist.template"
DEST_DIR="${HOME}/Library/LaunchAgents"
DEST_PLIST="${DEST_DIR}/com.yongju.restockduty.monitor.plist"
LABEL="com.yongju.restockduty.monitor"

mkdir -p "${DEST_DIR}" "${PROJECT_ROOT}/logs"

sed "s|__PROJECT_ROOT__|${PROJECT_ROOT}|g" "${TEMPLATE}" > "${DEST_PLIST}"

launchctl bootout "gui/${UID}" "${DEST_PLIST}" >/dev/null 2>&1 || true
launchctl bootstrap "gui/${UID}" "${DEST_PLIST}"
launchctl enable "gui/${UID}/${LABEL}"
launchctl kickstart -k "gui/${UID}/${LABEL}"

echo "Installed LaunchAgent at ${DEST_PLIST}"
