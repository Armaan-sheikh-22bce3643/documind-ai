FROM python:3.14.3-slim-bookworm@sha256:f21c0d5a44c56805654c15abccc1b2fd576c8d93aca0a3f74b4aba2dc92510e2

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/documind

COPY requirements-container.lock ./
RUN grep '^pip==' requirements-container.lock > /tmp/pip.lock \
    && python -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/pip.lock \
    && rm /tmp/pip.lock \
    && python -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements-container.lock \
    && python -m pip check \
    && python -c "import sys, pymupdf, psycopg; assert sys.version_info[:3] == (3, 14, 3); assert psycopg.pq.__impl__ == 'binary'"

RUN groupadd --gid 10001 documind && useradd --uid 10001 --gid 10001 --no-create-home documind
COPY app/ ./app/
COPY migrations/ ./migrations/
USER 10001:10001

HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=8 \
  CMD ["python", "-c", "import json, urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8001/api/health', timeout=2))['status'] == 'ok'"]
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1", "--limit-concurrency", "24", "--timeout-graceful-shutdown", "25", "--no-access-log", "--no-proxy-headers"]
