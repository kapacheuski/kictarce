# syntax=docker/dockerfile:1.7

FROM node:22-alpine AS frontend-builder
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VIEWER_ROOTS=/projects \
    KICTARCE_INTERNAL_DIR=/data/projects \
    PYTHONPATH=/app/backend \
    VIEWER_HOST=0.0.0.0 \
    VIEWER_PORT=8000
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git openssh-client \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 kictarce \
    && useradd --uid 10001 --gid kictarce --no-create-home --home-dir /app --shell /usr/sbin/nologin kictarce \
    && mkdir -p /app/backend /data/projects \
    && chown -R kictarce:kictarce /app /data

COPY --chown=kictarce:kictarce backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY --chown=kictarce:kictarce backend/app /app/backend/app
COPY --chown=kictarce:kictarce backend/kicad /app/backend/kicad
COPY --from=frontend-builder --chown=kictarce:kictarce /src/frontend/dist /app/frontend/dist
COPY --chown=kictarce:kictarce LICENSE THIRD_PARTY_NOTICES.md /app/

VOLUME ["/data"]
EXPOSE 8000
USER kictarce

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
