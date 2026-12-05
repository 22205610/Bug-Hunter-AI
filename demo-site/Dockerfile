FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml ./
COPY bughunter_demo ./bughunter_demo
RUN pip install . && useradd --create-home appuser
USER appuser

ENV DEMO_BUGS=all DEMO_SLOW_SCALE=1.0
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz')"
CMD ["uvicorn", "bughunter_demo.main:app", "--host", "0.0.0.0", "--port", "8080"]
