"""Unit and API tests for the SentinelOps infrastructure monitoring module."""

from datetime import datetime
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import psutil
import pytest

# Ensure the backend directory is importable when pytest runs from the repo root.
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.services.monitoring import (  # noqa: E402
    DiskMetrics,
    MemoryMetrics,
    MonitoringError,
    SystemMetrics,
    collect_system_metrics,
)

client = TestClient(app)


def _mock_virtual_memory() -> SimpleNamespace:
    return SimpleNamespace(
        percent=62.5,
        total=17179869184,
        used=10737418240,
        available=6442450944,
    )


def _mock_disk_usage() -> SimpleNamespace:
    return SimpleNamespace(
        percent=48.2,
        total=500107862016,
        used=241051989491,
        free=259055872525,
    )


def test_collect_system_metrics_returns_expected_values() -> None:
    """Verify collect_system_metrics maps mocked psutil values accurately."""
    with (
        patch("app.services.monitoring.psutil.cpu_percent", return_value=23.4),
        patch(
            "app.services.monitoring.psutil.virtual_memory",
            return_value=_mock_virtual_memory(),
        ),
        patch(
            "app.services.monitoring.psutil.disk_usage",
            return_value=_mock_disk_usage(),
        ),
    ):
        metrics = collect_system_metrics(disk_path="C:\\")

    assert isinstance(metrics, SystemMetrics)
    # Timestamp must be valid ISO 8601 format
    parsed_ts = datetime.fromisoformat(metrics.timestamp)
    assert parsed_ts.tzinfo is not None

    assert metrics.cpu_usage_percent == 23.4

    assert metrics.memory.usage_percent == 62.5
    assert metrics.memory.total_bytes == 17179869184
    assert metrics.memory.used_bytes == 10737418240
    assert metrics.memory.available_bytes == 6442450944

    assert metrics.disk.path == "C:\\"
    assert metrics.disk.usage_percent == 48.2
    assert metrics.disk.total_bytes == 500107862016
    assert metrics.disk.used_bytes == 241051989491
    assert metrics.disk.free_bytes == 259055872525


def test_collect_system_metrics_rejects_empty_disk_path() -> None:
    """Verify blank disk paths raise MonitoringError."""
    with pytest.raises(MonitoringError, match="non-empty"):
        collect_system_metrics(disk_path="   ")


def test_collect_system_metrics_wraps_psutil_error() -> None:
    """Verify psutil errors are wrapped in MonitoringError."""
    with patch(
        "app.services.monitoring.psutil.cpu_percent",
        side_effect=psutil.Error("sensor failure"),
    ):
        with pytest.raises(MonitoringError, match="Failed to collect system metrics"):
            collect_system_metrics()


def test_collect_system_metrics_validates_percentage_bounds() -> None:
    """Verify out-of-range metric values trigger MonitoringError."""
    with (
        patch("app.services.monitoring.psutil.cpu_percent", return_value=150.0),
        patch(
            "app.services.monitoring.psutil.virtual_memory",
            return_value=_mock_virtual_memory(),
        ),
        patch(
            "app.services.monitoring.psutil.disk_usage",
            return_value=_mock_disk_usage(),
        ),
    ):
        with pytest.raises(MonitoringError, match="Failed to collect system metrics"):
            collect_system_metrics()


def test_monitoring_metrics_endpoint_success() -> None:
    """Verify GET /api/v1/monitoring/metrics returns structured metrics JSON."""
    expected = SystemMetrics(
        timestamp="2026-12-27T05:34:10+00:00",
        cpu_usage_percent=23.4,
        memory=MemoryMetrics(
            usage_percent=62.5,
            total_bytes=17179869184,
            used_bytes=10737418240,
            available_bytes=6442450944,
        ),
        disk=DiskMetrics(
            path="D:\\",
            usage_percent=48.2,
            total_bytes=500107862016,
            used_bytes=241051989491,
            free_bytes=259055872525,
        ),
    )

    with patch("app.main.collect_system_metrics", return_value=expected):
        response = client.get("/api/v1/monitoring/metrics")

    assert response.status_code == 200
    assert response.json() == expected.model_dump()


def test_monitoring_metrics_endpoint_error() -> None:
    """Verify GET /api/v1/monitoring/metrics returns 503 on MonitoringError."""
    with patch(
        "app.main.collect_system_metrics",
        side_effect=MonitoringError("Failed to collect system metrics: disk error"),
    ):
        response = client.get("/api/v1/monitoring/metrics")

    assert response.status_code == 503
    data = response.json()
    assert data["status_code"] == 503
    assert data["error"] == "HTTP Error"
    assert "disk error" in data["detail"]
