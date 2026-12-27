# SentinelOps

FastAPI backend for host infrastructure monitoring and historical metrics collection.

## Implemented Endpoints

- `GET /` — Project name and API status
- `GET /health` — Backend health status and UTC timestamp
- `GET /api/v1/system/info` — Application metadata and version
- `GET /api/v1/monitoring/metrics` — Fresh live snapshot of CPU, RAM, and disk usage (via `psutil`)
- `GET /api/v1/monitoring/history` — Stored historical metrics in chronological order (oldest first)

Interactive API docs are available at `http://127.0.0.1:8000/docs`.

## Continuous Metric Collection

When the FastAPI application starts, its lifespan hook:

1. Automatically initializes the SQLite database and creates the `system_metrics` table if it does not exist.
2. Starts a single background `asyncio` task (`MetricsCollector` in `backend/app/services/collector.py`).
3. Reuses `collect_system_metrics()` every **5 seconds** in a worker thread (`asyncio.to_thread`) so API requests are never blocked.
4. Inserts every successful reading into SQLite using parameterized queries. Collection errors are logged without crashing the server.
5. Stops the background task cleanly on application shutdown.

`GET /api/v1/monitoring/metrics` always collects and returns a fresh reading directly from the host rather than querying stored history.

## Database Location

By default, metrics are stored in:

```text
backend/data/sentinelops.db
```

The database file is excluded from Git via `.gitignore`. You can override the path by setting the `DATABASE_PATH` environment variable (see `backend/.env.example`).

## Retrieving Historical Metrics

Query `GET /api/v1/monitoring/history`:

- Default: returns the latest **100** records, ordered oldest first.
- Custom limit: pass `?limit=<N>` where `1 <= N <= 1000`.
- Empty database: returns `[]`.

Examples in PowerShell:

```powershell
# Default (latest 100 records)
Invoke-RestMethod http://127.0.0.1:8000/api/v1/monitoring/history

# Latest 10 records
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/monitoring/history?limit=10"
```

## Changing the Collection Interval

Set `COLLECTION_INTERVAL_SECONDS` in your environment or in `backend/.env` (default is `5`):

```env
COLLECTION_INTERVAL_SECONDS=10
```

Restart the server for the new interval to take effect.

## Running the Backend (PowerShell)

```powershell
.\backend\.venv\Scripts\Activate.ps1
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

## Running Tests

From the repository root:

```powershell
backend\.venv\Scripts\python.exe -m pytest -v
```
