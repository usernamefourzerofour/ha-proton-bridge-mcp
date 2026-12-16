# ---- Stage 1: build the official Proton Mail Bridge from source -----------
FROM golang:1-trixie AS build
ARG BRIDGE_VERSION=3.27.2

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      git build-essential libsecret-1-dev libfido2-dev libcbor-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone --depth 1 --branch "v${BRIDGE_VERSION}" \
      https://github.com/ProtonMail/proton-bridge.git . \
 && make build-nogui \
 && ls -l bridge proton-bridge

# ---- Stage 2: runtime ------------------------------------------------------
FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates pass gnupg libsecret-1-0 libfido2-1 \
      tmux ttyd socat jq procps python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*

COPY mcp_server/requirements.txt /opt/mcp_server/requirements.txt
RUN python3 -m venv /opt/mcp \
 && /opt/mcp/bin/pip install --no-cache-dir -r /opt/mcp_server/requirements.txt

COPY --from=build /src/bridge /src/proton-bridge /usr/local/bin/
COPY mcp_server/ /opt/mcp_server/
COPY run.sh /run.sh
RUN chmod +x /run.sh

CMD ["/run.sh"]
