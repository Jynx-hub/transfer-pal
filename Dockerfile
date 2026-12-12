# Transfer Pal: one small container. SQLite lives on a mounted volume at /data.
# Build:  docker build -t transfer-pal .
# Run:    docker run -p 8000:8000 -v transfer-pal-data:/data transfer-pal
# Mock mode is the default; see DEPLOY.md before setting TRANSFER_PAL_MODE=real.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    TRANSFER_PAL_MODE=mock \
    TRANSFER_PAL_DB=/data/transfer-pal.db

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 pal \
    && mkdir -p /data && chown pal /data

USER pal
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz', timeout=2)"
CMD ["sh", "-c", "exec uvicorn transfer_pal.app:app --host 0.0.0.0 --port ${PORT}"]
