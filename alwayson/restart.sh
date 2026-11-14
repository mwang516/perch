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
# From the menu bar this runs with launchd's bare PATH, which doesn't include Homebrew's npm.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
npm --prefix "$PROJECT/dashboard" run build --silent || echo "dashboard build failed; restarting with the previous build" >&2
launchctl kickstart -k "gui/$UID/$LABEL"
echo "Perch restarted."
