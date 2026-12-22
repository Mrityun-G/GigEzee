# GigEzee API container, for Google Cloud Run (see docs/DEPLOY-GOOGLE-CLOUD.md).
#
#   docker build -t gigezee-api backend
#   docker run -p 8080:8080 --env-file backend/.env gigezee-api
#
# Python 3.11 to match backend/.python-version. Trixie's postgresql-client
# is version 17, so pg_dump can take the "--format sql" backup of a
# Supabase database on Postgres 15 or 17 (a pg_dump older than the server
# refuses to run). Pass --build-arg WITH_PG_DUMP=0 to leave it out.
FROM python:3.11-slim-trixie

ARG WITH_PG_DUMP=1

# PYTHONFAULTHANDLER: if a compiled library crashes, the log says where
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080

RUN if [ "$WITH_PG_DUMP" = "1" ]; then \
        apt-get update \
        && apt-get install -y --no-install-recommends postgresql-client \
        && rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Never run as root
RUN useradd --create-home --uid 10001 gigezee && chown -R gigezee /app
USER gigezee

# One process on purpose: the escalation sweeper, the rate limits and the
# security-event queue live in memory, so more workers (or more Cloud Run
# instances) would repeat sweeps and multiply the rate limits.
# Cloud Run sets $PORT. Uvicorn is left to trust no proxy: the app reads
# X-Forwarded-For itself, counting GIGEZEE_TRUSTED_PROXY_HOPS from the
# right (app/rate_limit.py), and X-Forwarded-Proto (app/request_guard.py).
# Trusting every proxy here would make request.client the caller-chosen
# first X-Forwarded-For entry.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT}" \
    --timeout-graceful-shutdown 20
