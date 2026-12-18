FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /runner

RUN groupadd --gid 10002 sandbox \
    && useradd --uid 10002 --gid 10002 --create-home --shell /usr/sbin/nologin sandbox

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY runner.py ./
RUN mkdir -p /workspaces && chown -R sandbox:sandbox /runner /workspaces

USER sandbox

EXPOSE 9000

CMD ["uvicorn", "runner:app", "--host", "0.0.0.0", "--port", "9000"]
