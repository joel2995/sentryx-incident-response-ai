FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/app/storage/hf
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl && rm -rf /var/lib/apt/lists/*
# CPU-only torch keeps the image ~1.5 GB smaller
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
# Data pipeline + indexes + models baked into the image so the container starts fast (rebuilt on start if missing)
RUN (python -m pipelines.itsm_etl || true) && python scripts/build_index.py && python scripts/train_models.py || true
# Least privilege: run as an unprivileged user that owns only the writable storage folder
RUN useradd --create-home --uid 10001 appuser && chown -R appuser /app/storage /app/data/processed /app/docs
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=5 CMD curl -fs http://localhost:8000/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
