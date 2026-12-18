FROM python:3.12.8-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install minimal OS tools (git for diff/status inspection on mounted workspaces)
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user for application execution
RUN groupadd --gid 10001 devagent \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin devagent

COPY pyproject.toml uv.lock README.md ./
COPY app ./app
COPY prompts ./prompts
COPY migrations ./migrations
COPY alembic.ini ./

RUN pip install --no-cache-dir . \
    && mkdir -p /app/.devagent \
    && chown -R devagent:devagent /app

USER devagent

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
