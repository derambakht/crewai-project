# CrewAI support system: React UI + Python API in one image  ->  http://localhost:8010
# server.py serves frontend/dist when it exists, so the UI and /api share one address.

# ---- frontend build ----
FROM node:24-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- backend ----
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    API_HOST=0.0.0.0 \
    API_PORT=8010

# OpenCV (used by rapidocr) and ONNX Runtime need these system libraries
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install -r requirements.txt

RUN useradd --create-home --uid 10001 app
COPY --chown=app:app backend/ ./
COPY --from=frontend --chown=app:app /app/frontend/dist /app/frontend/dist
# Runtime data (mounted as volumes in docker-compose.yml):
#   data/ conversations, run traces and the signed guardrail audit log,
#   .rag/ vector DB and models, .crewai/ CrewAI storage,
#   knowledge/uploads/ documents uploaded from the UI,
#   .guardrails/ RSA-2048 key pair of the guardrails (generated on first start)
RUN mkdir -p data .rag .crewai knowledge/uploads .guardrails \
 && chown -R app:app data .rag .crewai knowledge/uploads .guardrails \
 && chmod 700 .guardrails
USER app

EXPOSE 8010
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/api/health')" || exit 1
CMD ["python", "server.py"]
