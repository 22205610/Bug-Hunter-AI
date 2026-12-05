# Official Playwright image: Chromium + all system libraries preinstalled.
# Keep this tag in sync with the playwright pin in pyproject.toml.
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
COPY pyproject.toml ./
COPY bughunter_worker ./bughunter_worker
RUN pip install . \
    && mkdir -p /data/screenshots && chown pwuser:pwuser /data/screenshots
USER pwuser

HEALTHCHECK --interval=15s --timeout=5s --retries=5 \
  CMD arq --check bughunter_worker.main.WorkerSettings
CMD ["arq", "bughunter_worker.main.WorkerSettings"]
