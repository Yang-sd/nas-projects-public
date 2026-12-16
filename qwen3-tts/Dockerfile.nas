FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models/huggingface \
    HF_HUB_CACHE=/models/huggingface/hub \
    HF_HUB_OFFLINE=1 \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    PORT=7862

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 libsndfile1 sox \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --upgrade pip

COPY requirements-nas.txt ./

RUN python -m pip install --index-url https://download.pytorch.org/whl/cpu \
      torch==2.6.0 torchaudio==2.6.0 \
    && python -m pip install --no-deps qwen-tts==0.1.1 \
    && python -m pip install -r requirements-nas.txt

COPY nas_app.py download_models.py tts_core.py ./

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin tts \
    && mkdir -p /data/audio /models/huggingface \
    && chown -R tts:tts /app /data /models

USER 10001:10001
EXPOSE 7862

# Models are provisioned into the persistent cache before deployment. Start the
# API without network access; inference loads only from the local cache.
CMD ["sh", "-c", "exec uvicorn nas_app:app --host 0.0.0.0 --port ${PORT:-7862} --workers 1"]
