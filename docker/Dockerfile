# syntax=docker/dockerfile:1
#
# llmop container image. Build from the REPOSITORY ROOT (the compose files in this
# folder do it for you):
#
#   docker build -f docker/Dockerfile -t llmop:local .
#
# Runtime layout:
#   /config/config.yaml   your config, mounted read-only (see docker/README.md)
#   /data                 SQLite database (API keys, sessions, usage) - a volume
# "llmop serve" runs both listeners on 127.0.0.1 INSIDE the container (8781 admin page
# + local /v1, 8782 public API) and starts cloudflared itself when the tunnel is
# switched on; nothing is published. Manage it with "docker compose exec llmop llmop ...".

# ---- stage 1: build the wheel ------------------------------------------------
FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --disable-pip-version-check --upgrade pip \
 && pip wheel --no-cache-dir --disable-pip-version-check --no-deps --wheel-dir /dist .

# ---- stage 2: runtime --------------------------------------------------------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LLMOP_IN_CONTAINER=1 \
    LLMOP_CONFIG=/config/config.yaml \
    LLMOP_DATA_DIR=/data \
    TZ=UTC

# tzdata: daily / monthly quotas reset at midnight of TZ (set TZ in compose).
# The service runs as an unprivileged user (uid 10001), never as root.
# cloudflared: the public tunnel (switched on/off at runtime by llmop).
ARG TARGETARCH
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata ca-certificates curl \
 && curl -fsSL --retry 6 --retry-all-errors --retry-delay 5 --connect-timeout 20 \
      -o /usr/local/bin/cloudflared \
      "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${TARGETARCH:-amd64}" \
 && chmod 0755 /usr/local/bin/cloudflared \
 && /usr/local/bin/cloudflared --version \
 && apt-get purge -y curl && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 llmop \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /data \
            --shell /usr/sbin/nologin llmop \
 && mkdir -p /data /config \
 && chown 10001:10001 /data

COPY --from=build /dist/*.whl /tmp/
RUN for w in /tmp/*.whl; do pip install "${w}[server]"; done && rm -f /tmp/*.whl

USER 10001:10001
WORKDIR /data
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8781/health', timeout=4).status == 200 else 1)"]

# "docker compose run --rm llmop <command>" runs other llmop commands, e.g. hash-password;
# "docker compose exec llmop llmop <command>" talks to the running node (create-key, tunnel on).
ENTRYPOINT ["llmop", "--config", "/config/config.yaml"]
CMD ["serve"]
