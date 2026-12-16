# ---- Stage 1: build the official Proton Mail Bridge from source -----------
FROM golang:1-trixie AS build
ARG BRIDGE_VERSION=3.27.2

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      git build-essential libsecret-1-dev libfido2-dev libcbor-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY ha_control.go /tmp/ha_control.go
RUN git clone --depth 1 --branch "v${BRIDGE_VERSION}" \
      https://github.com/ProtonMail/proton-bridge.git . \
 && cp /tmp/ha_control.go internal/frontend/cli/ha_control.go \
 && grep -q 'return fe$' internal/frontend/cli/frontend.go \
 && sed -i '/return fe$/i\    fe.setupHA()' internal/frontend/cli/frontend.go \
 && make build-nogui \
 && ls -l bridge proton-bridge

# ---- ttyd: not packaged in Debian trixie; use the official static build ----
FROM debian:trixie-slim AS ttyd
ARG TARGETARCH
ARG TTYD_VERSION=1.7.7
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    case "${TARGETARCH:-$(dpkg --print-architecture)}" in \
      amd64) asset=ttyd.x86_64; sum=8a217c968aba172e0dbf3f34447218dc015bc4d5e59bf51db2f2cd12b7be4f55 ;; \
      arm64) asset=ttyd.aarch64; sum=b38acadd89d1d396a0f5649aa52c539edbad07f4bc7348b27b4f4b7219dd4165 ;; \
      *) echo "Unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /ttyd "https://github.com/tsl0922/ttyd/releases/download/${TTYD_VERSION}/${asset}"; \
    echo "${sum}  /ttyd" | sha256sum -c -; \
    chmod +x /ttyd

# ---- Stage 2: runtime ------------------------------------------------------
FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates openssl pass gnupg libsecret-1-0 libfido2-1 tmux socat procps \
 && rm -rf /var/lib/apt/lists/*

COPY --from=build /src/bridge /src/proton-bridge /usr/local/bin/
COPY --from=ttyd /ttyd /usr/local/bin/ttyd
COPY run.sh /run.sh
COPY health.sh /health.sh
HEALTHCHECK --start-period=120s --interval=30s --timeout=20s --retries=3 CMD ["bash", "/health.sh"]
RUN chmod +x /run.sh

CMD ["/run.sh"]
