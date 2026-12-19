# syntax=docker/dockerfile:1
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=trust,target=/etc/ssl/certs/ca-certificates.crt \
    python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt && \
    mkdir /data && chown 10001:10001 /data
# Code stays owned by root: the service user can write only /data (volume) and /tmp (tmpfs).
COPY reef/ reef/
ENV REEF_DB=/data/reef.sqlite3 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
USER 10001:10001
EXPOSE 8787
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/healthz', timeout=2)"
# --limit-concurrency caps open connections and in-flight requests; beyond it uvicorn answers 503 at once,
# including to the health check, which tolerates three consecutive failures. Reef's own query caps
# (REEF_MAX_CONCURRENT_QUERIES, REEF_MAX_QUEUED_QUERIES) still return 429 below this limit.
# --no-access-log: Reef writes its own access line (logger reef.access) with timestamp and duration.
# --timeout-graceful-shutdown: on SIGTERM, in-flight requests get this long before shutdown proceeds;
# keep it below compose's stop_grace_period so the final WAL checkpoint runs before SIGKILL.
CMD ["python", "-m", "uvicorn", "reef.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8787", \
     "--limit-concurrency", "64", "--no-access-log", "--timeout-graceful-shutdown", "20"]
