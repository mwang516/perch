#!/bin/zsh
# Restarts the menu bar app so it picks up code, config or icon changes. Also rebuilds the dashboard.
# Works whether Perch is running or was quit from the menu.
set -euo pipefail
PROJECT="${0:A:h:h}"
LABEL="com.perch.agent"
if ! launchctl print "gui/$UID/$LABEL" >/dev/null 2>&1; then
  echo "Perch isn't installed. Run alwayson/install.sh first." >&2
  exit 1
fi
npm --prefix "$PROJECT/dashboard" run build --silent
launchctl kickstart -k "gui/$UID/$LABEL"
echo "Perch restarted."
