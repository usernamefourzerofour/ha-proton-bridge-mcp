#!/usr/bin/env bash
# Starts Proton Mail Bridge (CLI in tmux), the web terminal (ingress),
# optional SMTP/IMAP relays and the MCP server, and keeps them running.
set -euo pipefail

OPTS=/data/options.json
export HOME=/data
export TERM=xterm-256color
export GNUPGHOME=/data/.gnupg

opt() { jq -r --arg k "$1" '.[$k] // empty' "$OPTS"; }

log() { echo "[proton-bridge-mcp] $*"; }

# ---- 1. Keychain: GPG key + pass (Bridge stores its vault key here) -------
if [ ! -d "$HOME/.password-store" ]; then
  log "First start: creating GPG key and pass store..."
  mkdir -p "$GNUPGHOME" && chmod 700 "$GNUPGHOME"
  gpg --batch --passphrase '' --quick-gen-key 'Proton Bridge HA <bridge@localhost>' default default never
  FPR=$(gpg --list-keys --with-colons | awk -F: '/^fpr/ {print $10; exit}')
  pass init "$FPR"
fi

# ---- 2. MCP token ----------------------------------------------------------
TOKEN=$(opt mcp_token)
if [ -z "$TOKEN" ]; then
  if [ ! -s /data/mcp_token ]; then
    head -c 32 /dev/urandom | base64 | tr -d '/+=\n' > /data/mcp_token
    chmod 600 /data/mcp_token
  fi
  TOKEN=$(cat /data/mcp_token)
  log "MCP token (auto-generated, stored in /data/mcp_token): $TOKEN"
fi

# ---- 3. Processes ----------------------------------------------------------
start_bridge() {
  log "Starting Proton Mail Bridge (CLI)..."
  tmux new-session -d -s bridge -x 200 -y 50 "bridge --cli"
}

start_mcp() {
  BRIDGE_USER=$(opt imap_username) \
  BRIDGE_PASSWORD=$(opt imap_password) \
  FROM_ADDRESS=$(opt from_address) \
  MCP_TOKEN="$TOKEN" \
  ALLOW_SEND=$(opt allow_send) \
  ALLOW_MODIFY=$(opt allow_modify) \
  MCP_PORT=8765 \
    /opt/mcp/bin/python /opt/mcp_server/server.py &
  MCP_PID=$!
}

shutdown() {
  log "Stopping..."
  tmux kill-server 2>/dev/null || true
  kill $(jobs -p) 2>/dev/null || true
  exit 0
}
trap shutdown TERM INT

start_bridge

# Web terminal for the HA panel (ingress). Attaches to the Bridge CLI.
ttyd -p 8099 -W -t titleFixed="Proton Bridge" \
  bash -c 'tmux attach -t bridge 2>/dev/null || { echo "Bridge is starting, try again in a moment..."; sleep 5; }' &

if [ "$(opt expose_smtp)" = "true" ]; then
  log "SMTP relay on port 2525 -> Bridge 1025"
  socat TCP-LISTEN:2525,fork,reuseaddr TCP:127.0.0.1:1025 &
fi
if [ "$(opt expose_imap)" = "true" ]; then
  log "IMAP relay on port 2143 -> Bridge 1143"
  socat TCP-LISTEN:2143,fork,reuseaddr TCP:127.0.0.1:1143 &
fi

start_mcp

# ---- 4. Watchdog -----------------------------------------------------------
while true; do
  sleep 10 &
  wait $! || true
  if ! tmux has-session -t bridge 2>/dev/null; then
    log "Bridge stopped - restarting."
    start_bridge
  fi
  if ! kill -0 "$MCP_PID" 2>/dev/null; then
    log "MCP server stopped - restarting."
    start_mcp
  fi
done
