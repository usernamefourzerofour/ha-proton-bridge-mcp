#!/usr/bin/env bash
# Runs Proton Mail Bridge (CLI in tmux), the web interface for the HA panel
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
  tmux new-session -d -s bridge -x 200 -y 50 'bridge --cli; rc=$?; echo "$rc" > /run/bridge-exit; exit "$rc"'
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

panel-server &
pids+=($!)
start_bridge
# The web server binds to loopback. Only Supervisor can reach the ingress relay.
socat TCP4-LISTEN:8099,fork,reuseaddr,range=172.30.32.2/32 TCP4:127.0.0.1:8097 &
pids+=($!)
socat TCP4-LISTEN:2143,fork,reuseaddr TCP4:127.0.0.1:1143 &
pids+=($!)
socat TCP4-LISTEN:2525,fork,reuseaddr TCP4:127.0.0.1:1025 &
pids+=($!)

# Keep the slow TLS probes independent from the process watchdog.
probe_mail() {
  failures=0
  last_pin=""
  while true; do
    if pins=$(bash /health.sh 2>/dev/null); then
      failures=0
      if [[ "$pins" != "$last_pin" ]]; then
        log "Bridge SHA-256 fingerprints (IMAP then SMTP)"
        printf '%s\n' "$pins"
        last_pin=$pins
      fi
    else
      failures=$((failures+1))
      # Keep the panel available while the user is logging in.
      if (( failures == 3 )); then log "Bridge unavailable. Check login and mail ports."; fi
    fi
    sleep 15
  done
}
probe_mail &
pids+=($!)
restarts=0
started=$SECONDS
while true; do
  if [[ -s /run/bridge-panel-event ]]; then
    log "$(cat /run/bridge-panel-event)"
    rm -f /run/bridge-panel-event
  fi
  for pid in "${pids[@]}"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      log "Panel server or relay stopped. Exiting for Supervisor restart."
      exit 1
    fi
  done
  if ! tmux has-session -t bridge 2>/dev/null; then
    code=unknown
    if [[ -s /run/bridge-exit ]]; then
      read -r code < /run/bridge-exit || true
      rm -f /run/bridge-exit
    fi
    if (( SECONDS - started > 60 )); then restarts=0; fi
    if (( restarts < 5 )); then restarts=$((restarts+1)); fi
    delay=$((1 << (restarts-1)))
    log "Bridge stopped (exit=$code, uptime=$((SECONDS-started))s). Restarting in ${delay}s."
    if [[ -r /sys/fs/cgroup/memory.events ]]; then
      awk '$1=="oom_kill"{print "[proton-bridge] Container OOM kills since startup: " $2}' /sys/fs/cgroup/memory.events
    fi
    sleep "$delay" &
    sleep_pid=$!
    wait "$sleep_pid"
    started=$SECONDS
    start_bridge
  fi
  sleep 2 &
  sleep_pid=$!
  wait "$sleep_pid"
done
