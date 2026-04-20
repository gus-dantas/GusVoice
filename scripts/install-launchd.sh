#!/bin/zsh
# Install the GusVoice daemon as a per-user LaunchAgent.
# Starts automatically at login, restarts on crash.

set -euo pipefail

PLIST_SRC="$(cd "$(dirname "$0")" && pwd)/com.gusdantas.gusvoice.plist"
PLIST_DST="$HOME/Library/LaunchAgents/com.gusdantas.gusvoice.plist"
ENV_FILE="$HOME/.config/gusvoice/env"

if [[ ! -f "$ENV_FILE" ]]; then
    echo "Missing $ENV_FILE. Create it with ELEVENLABS_API_KEY=... before installing." >&2
    exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents"
cp "$PLIST_SRC" "$PLIST_DST"

# Unload first in case a previous version is loaded.
launchctl unload "$PLIST_DST" 2>/dev/null || true
launchctl load -w "$PLIST_DST"

sleep 1

if curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7319/status | grep -q '^200$'; then
    echo "GusVoice daemon loaded and responding on :7319."
else
    echo "Plist loaded, but daemon not responding yet. Check /tmp/gusvoice.err.log." >&2
    exit 1
fi
