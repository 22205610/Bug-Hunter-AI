# Build context: the repository root (docker-compose.yml), so the image can include the agent
# and the shared database package. worker/Dockerfile.dockerignore limits what is sent.
# Official Playwright image: Chromium + all system libraries preinstalled.
# Keep this tag in sync with the playwright pins in worker/ and agent/pyproject.toml.
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH
WORKDIR /app

# Isolated venv (Ubuntu's system Python is "externally managed", PEP 668).
# The base image lacks python3-venv (ensurepip), so install it first.
# --system-site-packages reuses the image's Playwright, whose browsers are already installed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3-venv \
    && rm -rf /var/lib/apt/lists/* \
    && python -m venv --system-site-packages /opt/venv
COPY db/pyproject.toml ./db/
COPY db/bughunter_db ./db/bughunter_db
COPY agent/pyproject.toml ./agent/
COPY agent/bughunter_agent ./agent/bughunter_agent
COPY worker/pyproject.toml ./worker/
COPY worker/bughunter_worker ./worker/bughunter_worker
RUN pip install ./db ./agent ./worker \
    && mkdir -p /data/screenshots && chown pwuser:pwuser /data/screenshots
USER pwuser

HEALTHCHECK --interval=15s --timeout=5s --retries=5 \
  CMD arq --check bughunter_worker.main.WorkerSettings
CMD ["arq", "bughunter_worker.main.WorkerSettings"]
