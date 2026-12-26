# ---- Stage 1: build the official Proton Mail Bridge from source -----------
FROM golang:1-trixie AS build
ARG BRIDGE_VERSION=3.27.3

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      git build-essential libsecret-1-dev libfido2-dev libcbor-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY panel_server.go panel.html panel.js panel.css /tmp/
RUN cd /tmp && CGO_ENABLED=0 go build -o /panel-server panel_server.go
COPY ha_control.go ha_panel.go ha_setup.go /tmp/
RUN git clone --depth 1 --branch "v${BRIDGE_VERSION}" \
      https://github.com/ProtonMail/proton-bridge.git . \
 && cp /tmp/ha_*.go internal/frontend/cli/ \
 && grep -q 'return fe$' internal/frontend/cli/frontend.go \
 && sed -i '/return fe$/i\    fe.setupHA()' internal/frontend/cli/frontend.go \
 && make build-nogui \
 && ls -l bridge proton-bridge

# ---- Stage 2: runtime ------------------------------------------------------
FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates openssl pass gnupg libsecret-1-0 libfido2-1 tmux socat procps \
 && rm -rf /var/lib/apt/lists/*

COPY --from=build /src/bridge /src/proton-bridge /usr/local/bin/
COPY --from=build /panel-server /usr/local/bin/
COPY run.sh /run.sh
COPY health.sh /health.sh
HEALTHCHECK --start-period=120s --interval=30s --timeout=20s --retries=3 CMD ["bash", "/health.sh"]
RUN chmod +x /run.sh

CMD ["/run.sh"]
