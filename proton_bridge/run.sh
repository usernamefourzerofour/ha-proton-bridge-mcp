#!/usr/bin/env bash
# Runs Proton Mail Bridge (CLI in tmux), the web terminal for the HA panel
# (ingress) and relays so the Proton Mail integration can reach IMAP/SMTP.
set -euo pipefail

export HOME=/data
export TERM=xterm-256color
export GNUPGHOME=/data/.gnupg

log() { echo "[proton-bridge] $*"; }

# ---- Keychain: GPG key + pass (Bridge keeps its vault key here) -----------
if [ ! -d "$HOME/.password-store" ]; then
  log "First start: creating GPG key and pass store..."
  mkdir -p "$GNUPGHOME" && chmod 700 "$GNUPGHOME"
  gpg --batch --passphrase '' --quick-gen-key 'Proton Bridge HA <bridge@localhost>' default default never
  FPR=$(gpg --list-keys --with-colons | awk -F: '/^fpr/ {print $10; exit}')
  pass init "$FPR"
fi

start_bridge() {
  log "Starting Proton Mail Bridge (CLI)..."
  tmux new-session -d -s bridge -x 200 -y 50 "bridge --cli"
}

shutdown() {
  log "Stopping..."
  tmux kill-server 2>/dev/null || true
  kill $(jobs -p) 2>/dev/null || true
  exit 0
}
trap shutdown TERM INT

start_bridge

# Web terminal for the HA panel (ingress), attached to the Bridge CLI.
ttyd -p 8099 -W -t titleFixed="Proton Bridge" \
  bash -c 'tmux attach -t bridge 2>/dev/null || { echo "Bridge is starting, try again in a moment..."; sleep 5; }' &

# Bridge only listens on 127.0.0.1. These relays make it reachable for Home
# Assistant on the internal network (and on the LAN if you map the ports).
socat TCP-LISTEN:2143,fork,reuseaddr TCP:127.0.0.1:1143 &
socat TCP-LISTEN:2525,fork,reuseaddr TCP:127.0.0.1:1025 &
log "IMAP on port 2143, SMTP on port 2525 (STARTTLS, Bridge username + Bridge password)."

while true; do
  sleep 10 &
  wait $! || true
  if ! tmux has-session -t bridge 2>/dev/null; then
    log "Bridge stopped - restarting."
    start_bridge
  fi
done
