FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml ./
COPY bughunter_worker ./bughunter_worker
RUN pip install . && useradd --create-home appuser
USER appuser

HEALTHCHECK --interval=15s --timeout=5s --retries=5 \
  CMD arq --check bughunter_worker.main.WorkerSettings
CMD ["arq", "bughunter_worker.main.WorkerSettings"]
