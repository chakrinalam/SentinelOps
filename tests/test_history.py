"""Tests for SQLite storage, continuous collector, and historical metrics API."""

import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch

import pytest

# Ensure the backend directory is importable when pytest runs from the repo root.
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from app.database import (  # noqa: E402
    get_metrics_history,
    init_db,
    save_metrics,
)
from app.main import app  # noqa: E402
from app.services.collector import MetricsCollector  # noqa: E402
from app.services.monitoring import (  # noqa: E402
    DiskMetrics,
    MemoryMetrics,
    MonitoringError,
    SystemMetrics,
)

client = TestClient(app)


def _sample_metrics(timestamp: str, cpu: float = 25.0) -> SystemMetrics:
    return SystemMetrics(
        timestamp=timestamp,
        cpu_usage_percent=cpu,
        memory=MemoryMetrics(
            usage_percent=60.0,
            total_bytes=16_000_000_000,
            used_bytes=9_600_000_000,
            available_bytes=6_400_000_000,
        ),
        disk=DiskMetrics(
            path="D:\\",
            usage_percent=40.0,
            total_bytes=500_000_000_000,
            used_bytes=200_000_000_000,
            free_bytes=300_000_000_000,
        ),
    )


def test_init_db_creates_table(tmp_path: Path) -> None:
    """Verify init_db creates the SQLite file and system_metrics table."""
    db_file = tmp_path / "nested" / "metrics.db"
    result_path = init_db(db_file)

    assert result_path == db_file
    assert db_file.exists()

    with closing(sqlite3.connect(db_file)) as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='system_metrics'"
        ).fetchone()
    assert row is not None
    assert row[0] == "system_metrics"


def test_save_metrics_inserts_record(tmp_path: Path) -> None:
    """Verify save_metrics inserts a row with all expected metric fields."""
    db_file = tmp_path / "metrics.db"
    init_db(db_file)

    sample = _sample_metrics("2026-12-27T06:00:00+00:00", cpu=31.5)
    row_id = save_metrics(sample, db_path=db_file)

    assert row_id == 1
    records = get_metrics_history(limit=10, db_path=db_file)
    assert len(records) == 1
    record = records[0]
    assert record.id == 1
    assert record.timestamp == sample.timestamp
    assert record.cpu_usage_percent == 31.5
    assert record.memory_usage_percent == 60.0
    assert record.memory_total_bytes == 16_000_000_000
    assert record.memory_used_bytes == 9_600_000_000
    assert record.memory_available_bytes == 6_400_000_000
    assert record.disk_path == "D:\\"
    assert record.disk_usage_percent == 40.0
    assert record.disk_total_bytes == 500_000_000_000
    assert record.disk_used_bytes == 200_000_000_000
    assert record.disk_free_bytes == 300_000_000_000


def test_get_metrics_history_chronological_and_limit(tmp_path: Path) -> None:
    """Verify history returns latest N records ordered oldest first."""
    db_file = tmp_path / "metrics.db"
    init_db(db_file)

    for idx in range(5):
        save_metrics(
            _sample_metrics(f"2026-12-27T06:00:0{idx}+00:00", cpu=10.0 + idx),
            db_path=db_file,
        )

    latest_three = get_metrics_history(limit=3, db_path=db_file)
    assert [r.id for r in latest_three] == [3, 4, 5]
    assert [r.cpu_usage_percent for r in latest_three] == [12.0, 13.0, 14.0]


def test_history_endpoint_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify GET /api/v1/monitoring/history returns [] when no records exist."""
    db_file = tmp_path / "empty.db"
    init_db(db_file)
    monkeypatch.setenv("DATABASE_PATH", str(db_file))

    response = client.get("/api/v1/monitoring/history")
    assert response.status_code == 200
    assert response.json() == []


def test_history_endpoint_with_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify GET /api/v1/monitoring/history respects the limit query param."""
    db_file = tmp_path / "history.db"
    init_db(db_file)
    monkeypatch.setenv("DATABASE_PATH", str(db_file))

    for idx in range(4):
        save_metrics(
            _sample_metrics(f"2026-12-27T06:01:0{idx}+00:00", cpu=20.0 + idx),
            db_path=db_file,
        )

    response = client.get("/api/v1/monitoring/history?limit=2")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert [item["id"] for item in data] == [3, 4]
    assert data[0]["timestamp"] == "2026-12-27T06:01:02+00:00"
    assert data[1]["timestamp"] == "2026-12-27T06:01:03+00:00"


@pytest.mark.parametrize("bad_limit", ["0", "-1", "1001", "abc"])
def test_history_endpoint_invalid_limit(bad_limit: str) -> None:
    """Verify invalid limit query parameters return HTTP 422."""
    response = client.get(f"/api/v1/monitoring/history?limit={bad_limit}")
    assert response.status_code == 422
    body = response.json()
    assert body["status_code"] == 422


def test_collector_stores_reading(tmp_path: Path) -> None:
    """Verify MetricsCollector.collect_once saves a reading into SQLite."""
    db_file = tmp_path / "collector.db"
    init_db(db_file)
    collector = MetricsCollector(interval_seconds=60.0, db_path=db_file)
    sample = _sample_metrics("2026-12-27T06:05:00+00:00", cpu=44.4)

    with patch("app.services.collector.collect_system_metrics", return_value=sample):
        succeeded = asyncio.run(collector.collect_once())

    assert succeeded is True
    records = get_metrics_history(limit=10, db_path=db_file)
    assert len(records) == 1
    assert records[0].cpu_usage_percent == 44.4
    assert records[0].timestamp == sample.timestamp


def test_collector_handles_collection_failure_gracefully(tmp_path: Path) -> None:
    """Verify collector logs errors and returns False instead of crashing."""
    db_file = tmp_path / "collector_err.db"
    init_db(db_file)
    collector = MetricsCollector(interval_seconds=60.0, db_path=db_file)

    with patch(
        "app.services.collector.collect_system_metrics",
        side_effect=MonitoringError("sensor unavailable"),
    ):
        succeeded = asyncio.run(collector.collect_once())

    assert succeeded is False
    assert get_metrics_history(limit=10, db_path=db_file) == []


def test_collector_prevents_duplicate_tasks_and_stops_cleanly(tmp_path: Path) -> None:
    """Verify starting the collector twice keeps a single task and stops cleanly."""
    db_file = tmp_path / "collector_lifecycle.db"
    init_db(db_file)
    collector = MetricsCollector(interval_seconds=60.0, db_path=db_file)
    sample = _sample_metrics("2026-12-27T06:10:00+00:00", cpu=19.5)

    async def _exercise() -> None:
        await collector.start()
        first_task = collector._task
        await collector.start()
        assert collector._task is first_task
        assert collector.is_running is True
        # Yield briefly so the background task runs its first collection cycle.
        await asyncio.sleep(0.05)
        await collector.stop()
        assert collector.is_running is False

    with patch("app.services.collector.collect_system_metrics", return_value=sample):
        asyncio.run(_exercise())

    # The collector ran immediately on startup and stored at least one record.
    records = get_metrics_history(limit=10, db_path=db_file)
    assert len(records) >= 1
    assert records[0].cpu_usage_percent == 19.5


def test_current_metrics_endpoint_returns_fresh_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify GET /api/v1/monitoring/metrics returns a live reading, not DB history."""
    db_file = tmp_path / "fresh.db"
    init_db(db_file)
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    save_metrics(_sample_metrics("2026-12-27T06:00:00+00:00", cpu=11.0), db_path=db_file)

    fresh = _sample_metrics("2026-12-27T06:20:00+00:00", cpu=77.7)
    with patch("app.main.collect_system_metrics", return_value=fresh):
        response = client.get("/api/v1/monitoring/metrics")

    assert response.status_code == 200
    assert response.json()["cpu_usage_percent"] == 77.7
    assert response.json()["timestamp"] == "2026-12-27T06:20:00+00:00"
