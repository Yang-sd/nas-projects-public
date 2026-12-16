FROM python:3.12-alpine

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 IDEA_DESK_UNIFIED_AUTH_ENABLED=true

COPY index.html styles.css app.js governance.html governance.css governance.js theme.js performance.js server.py unified_auth.py ./
COPY ideas_v2 ./ideas_v2
COPY schemas ./schemas
COPY scripts ./scripts

RUN mkdir -p /app/data
RUN python3 -m py_compile server.py unified_auth.py ideas_v2/*.py scripts/*.py

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python3 -c "from urllib.request import urlopen; assert urlopen('http://127.0.0.1:8080/healthz').read() == b'ok'"

CMD ["python3", "server.py"]
