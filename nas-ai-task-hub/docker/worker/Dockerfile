FROM node:22-bookworm-slim

ARG CODEX_VERSION=0.148.0-alpha.9

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl dnsutils file git jq procps ripgrep sqlite3 \
        unzip wget python3 python3-pip python3-docx python3-jsonschema \
        python3-openpyxl python3-pypdf2 tini \
    && npm install --global "@openai/codex@${CODEX_VERSION}" \
    && pip3 install --no-cache-dir --break-system-packages "psycopg[binary]==3.2.13" \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 worker \
    && useradd --uid 10001 --gid worker --home-dir /home/worker --create-home worker

WORKDIR /app
COPY src /app/src
COPY schemas /app/schemas
COPY prompts /app/prompts
COPY clients /app/clients
COPY openapi.json /app/openapi.json
COPY docker/worker/entrypoint.sh /usr/local/bin/worker-entrypoint
RUN chmod 0755 /usr/local/bin/worker-entrypoint \
    && mkdir -p /data /home/worker/.codex \
    && chown -R worker:worker /data /home/worker

ENV PYTHONPATH=/app/src \
    HOME=/home/worker \
    CODEX_HOME=/home/worker/.codex \
    OPENAI_API_KEY=cc-switch-internal \
    AI_HUB_SCHEMA_ROOT=/app/schemas

USER root
EXPOSE 8080
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/worker-entrypoint"]
