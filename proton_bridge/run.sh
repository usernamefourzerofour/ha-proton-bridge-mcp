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

# Separate local management identity, never sent to the add-on log.
(
  umask 077
  mkdir -p /data/.ha-control
  cd /data/.ha-control
  if [[ ! -s key.pem || ! -s cert.pem ]]; then
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
      -subj /CN=proton-bridge-ha -days 3650 -keyout key.pem -out cert.pem
  fi
  if [[ ! -s token ]]; then openssl rand -hex 32 > token; fi
)

pids=()
cleanup() {
  trap - EXIT INT TERM
  kill "${pids[@]}" 2>/dev/null || true
  tmux kill-server 2>/dev/null || true
  if [[ -n "${sleep_pid:-}" ]]; then kill "$sleep_pid" 2>/dev/null || true; fi
  wait || true
}
trap cleanup EXIT
trap 'exit 0' TERM INT

start_bridge
# Only Supervisor can reach the writable terminal. No client headers are trusted.
ttyd -i 127.0.0.1 -p 8098 -W -t titleFixed="Proton Bridge" \
  bash -c 'exec tmux attach -t bridge' &
pids+=($!)
socat TCP4-LISTEN:8099,fork,reuseaddr,range=172.30.32.2/32 TCP4:127.0.0.1:8098 &
pids+=($!)
socat TCP4-LISTEN:2143,fork,reuseaddr TCP4:127.0.0.1:1143 &
pids+=($!)
socat TCP4-LISTEN:2525,fork,reuseaddr TCP4:127.0.0.1:1025 &
pids+=($!)

failures=0
last_pin=""
while true; do
  for pid in "${pids[@]}"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      log "Terminal or relay stopped. Exiting for Supervisor restart."
      exit 1
    fi
  done
  if ! tmux has-session -t bridge 2>/dev/null; then
    log "Restarting Bridge CLI."
    start_bridge
  fi
  if pins=$(bash /health.sh 2>/dev/null); then
    failures=0
    if [[ "$pins" != "$last_pin" ]]; then
      log "Bridge SHA-256 fingerprints (IMAP then SMTP)"
      printf '%s\n' "$pins"
      last_pin=$pins
    fi
  else
    failures=$((failures+1))
    # Keep the terminal alive while the user is logging in.
    if (( failures == 3 )); then log "Bridge unavailable. Check login and mail ports."; fi
  fi
  sleep 15 &
  sleep_pid=$!
  wait "$sleep_pid"
done
