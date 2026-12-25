# Backend API

The backend is a FastAPI application managed with [uv](https://docs.astral.sh/uv/).

## Windows development

Install uv. From the repository root, start PostgreSQL; then run the backend
commands from the `backend` directory in PowerShell:

```powershell
docker compose up -d db
```

From the `backend` directory:

```powershell
uv sync
uv run alembic upgrade head
uv run fastapi dev
```

In a second terminal, from `backend`, start the CSV worker:

```powershell
uv run python -m app.worker
```

The API is available at <http://localhost:8000>. Interactive API documentation is
at <http://localhost:8000/docs>. To use the frontend's API proxy, run
`uv run fastapi dev --port 8080`.

The local database is `healthdatadb`, using `healthdatauser` and the development
password `123456`. `GET /health/database` checks the backend's database connection
and returns HTTP 503 if it cannot connect. The SQLModel engine and session helper
are in `app/core/database.py` and `app/api/deps.py`. Set `DATABASE_URL` to
override the connection string.
To change the local database password, set `POSTGRES_PASSWORD` when starting
Compose and use the same password in `DATABASE_URL`.
The Alembic migration creates the users, health data, and health metrics tables
from the previous Java project's Flyway scripts; the migration files are under
`app/alembic/`. Run `uv run alembic upgrade head` after starting PostgreSQL to
apply it.

Run the tests with:

```powershell
uv run pytest
```

## Linux deployment with Docker

Build and run the container from the `backend` directory:

```sh
docker build -t yourhealth-yourdata-api .
docker run --rm -p 8080:8080 yourhealth-yourdata-api
```

The container listens on port 8080. The `/health` endpoint can be used for a basic
health check.

## Implemented API routes

- `POST /api/v1/users` creates a user from JSON or registers a user with a CSV
  upload using multipart form data.
- `GET /api/v1/users/{username}` retrieves a user.
- `POST /api/v1/users/{username}/health-data` queues one CSV for an existing user.
- `GET /api/v1/users/{username}/health-data` returns processing status and progress.
- `GET /api/v1/users/{username}/health-data/metrics?limit=100&offset=0` returns
  one page of completed metrics, ordered by measurement time and ID. `limit`
  defaults to 100 and cannot exceed 100; `offset` defaults to 0. The response
  includes `items`, `limit`, `offset`, and `hasMore`.

Passwords supplied during JSON user creation are stored as salted scrypt hashes.

CSV uploads currently support Samsung Health heart-rate exports. The API stores
the original CSV bytes and queues the upload; a separate worker parses it in
configurable batches. Valid rows are added to `health_metrics` using `start_time`
(converted to UTC with `time_offset`), `heart_rate`, optional `max`/`min`, and the
source label `Samsung Health`. Invalid data rows are skipped, while an
unsupported metric type is rejected during upload. Metrics are exposed only after
processing completes. Transient failures are retried with exponential backoff;
malformed CSVs are marked failed. The worker reclaims jobs whose processing lease
expires after a crash.

Worker and upload settings can be configured with environment variables:

- `HEALTH_DATA_BATCH_SIZE` (default `500` source rows per batch)
- `HEALTH_DATA_MAX_ATTEMPTS` (default `3`)
- `HEALTH_DATA_RETRY_BASE_SECONDS` (default `5`, doubled after each retry)
- `HEALTH_DATA_WORKER_POLL_SECONDS` (default `1`)
- `HEALTH_DATA_WORKER_LEASE_SECONDS` (default `600`)
- `HEALTH_DATA_MAX_UPLOAD_BYTES` (default `10485760`, or 10 MiB)

A 1 MiB CSV is within the default upload limit. Batch processing limits parsed
metric memory, though the current database-backed upload path still reads the raw
CSV bytes into memory; object storage and streaming would be appropriate if files
grow substantially beyond this size.
