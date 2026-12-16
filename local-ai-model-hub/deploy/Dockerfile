FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY data ./data
EXPOSE 8130
CMD ["python", "-m", "local_ai_model_hub", "--host", "0.0.0.0", "--port", "8130", "--data", "/app/data/hub.json"]
