FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY backend backend
COPY worker worker
RUN pip install --no-cache-dir .
COPY .env.example .env
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
