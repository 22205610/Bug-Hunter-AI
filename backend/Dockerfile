# Build context: the repository root (docker-compose.yml), so the image can include the shared
# database package. backend/Dockerfile.dockerignore limits what is sent to the two packages.
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY db/pyproject.toml ./db/
COPY db/bughunter_db ./db/bughunter_db
COPY backend/pyproject.toml ./backend/
COPY backend/bughunter_api ./backend/bughunter_api
RUN pip install ./db ./backend && useradd --create-home appuser
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"
# Bring the schema to the latest migration, then serve. Safe with several replicas: the
# migration takes a PostgreSQL advisory lock (ADR 0014).
CMD ["sh", "-c", "bughunter-db upgrade && exec uvicorn --factory bughunter_api.main:create_app --host 0.0.0.0 --port 8000"]
