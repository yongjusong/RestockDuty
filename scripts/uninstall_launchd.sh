#!/bin/zsh
# Title: launchd uninstaller
# Version: 0.1.0
# Note: Unloads and removes the user LaunchAgent for the restock monitoring service.

set -euo pipefail

DEST_PLIST="${HOME}/Library/LaunchAgents/com.yongju.restockduty.monitor.plist"

if [[ -f "${DEST_PLIST}" ]]; then
  launchctl bootout "gui/${UID}" "${DEST_PLIST}" >/dev/null 2>&1 || true
  rm -f "${DEST_PLIST}"
  echo "Removed ${DEST_PLIST}"
else
  echo "No LaunchAgent installed at ${DEST_PLIST}"
fi
