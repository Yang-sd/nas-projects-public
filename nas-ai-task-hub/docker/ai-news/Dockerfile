FROM python:3.12-alpine

RUN apk add --no-cache ca-certificates su-exec \
    && pip install --no-cache-dir "psycopg[binary]==3.2.13" \
    && addgroup -g 10004 ai-news \
    && adduser -D -H -u 10004 -G ai-news ai-news \
    && mkdir -p /app/clients /app/scripts /app/docs/migrations /data \
    && chown -R ai-news:ai-news /app /data

WORKDIR /app
COPY platform-infra/packages/python/account-center-client /tmp/account-center-client
RUN pip install --no-cache-dir /tmp/account-center-client
COPY nas-ai-task-hub/clients/ai_news /app/clients/ai_news
COPY nas-ai-task-hub/clients/python /app/clients/python
COPY nas-ai-task-hub/scripts/ai-news-postgres.py /app/scripts/ai-news-postgres.py
COPY nas-ai-task-hub/scripts/ai-news-migrate.py /app/scripts/ai-news-migrate.py
COPY nas-ai-task-hub/scripts/ai-news-operations.py /app/scripts/ai-news-operations.py
COPY nas-ai-task-hub/docs/migrations /app/docs/migrations
COPY nas-ai-task-hub/docker/ai-news/entrypoint.sh /usr/local/bin/ai-news-entrypoint
RUN chmod 0755 /usr/local/bin/ai-news-entrypoint

ENV PYTHONPATH=/app/clients:/app/clients/python \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

EXPOSE 8091
ENTRYPOINT ["/usr/local/bin/ai-news-entrypoint"]
