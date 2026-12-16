#!/usr/bin/env bash
set -euo pipefail

probe() {
  timeout 7 openssl s_client -connect "127.0.0.1:$1" -starttls "$2" -showcerts </dev/null 2>/dev/null |
    openssl x509 -noout -fingerprint -sha256
}
tmux has-session -t bridge
timeout 2 bash -c 'exec 3<>/dev/tcp/127.0.0.1/8097'
timeout 2 bash -c 'exec 3<>/dev/tcp/127.0.0.1/8098'
probe 2143 imap
probe 2525 smtp
