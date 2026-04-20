#!/bin/zsh
# Remove the GusVoice LaunchAgent.

set -euo pipefail

PLIST_DST="$HOME/Library/LaunchAgents/com.gusdantas.gusvoice.plist"

if [[ -f "$PLIST_DST" ]]; then
    launchctl unload "$PLIST_DST" 2>/dev/null || true
    rm -f "$PLIST_DST"
    echo "GusVoice LaunchAgent removed."
else
    echo "No LaunchAgent installed at $PLIST_DST."
fi
