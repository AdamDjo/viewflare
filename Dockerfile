# ViewFlare in a container. Run it with `docker compose up` (see "Install with Docker" in the
# README): compose.yaml publishes the port on this computer only, which matters without accounts.

FROM node:24-alpine AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS package
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY backend/viewflare backend/viewflare
COPY --from=web /src/backend/viewflare/web backend/viewflare/web
COPY --from=web /src/backend/viewflare/web_pages backend/viewflare/web_pages
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir . \
    && /opt/venv/bin/pip uninstall --yes pip

FROM python:3.12-slim
RUN useradd --system --uid 10001 --user-group viewflare \
    && install -d -o viewflare -g viewflare -m 700 /data
COPY --from=package /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    VIEWFLARE_DATA_DIR=/data
WORKDIR /app
USER viewflare
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --start-interval=2s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % (os.environ.get('VIEWFLARE_PORT') or 8000), timeout=4)"]
CMD ["python", "-m", "viewflare"]
