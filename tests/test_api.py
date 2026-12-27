"""Basic endpoint tests for the SentinelOps Phase 1 FastAPI backend."""

from pathlib import Path
import sys

# Ensure the backend directory is importable when pytest runs from the repo root.
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


def test_read_root() -> None:
    """Verify GET / returns the project name and running status."""
    response = client.get("/")
    assert response.status_code == 200

    data = response.json()
    assert data["project"] == "SentinelOps"
    assert data["status"] == "running"
    assert "message" in data


def test_health_check() -> None:
    """Verify GET /health returns healthy status and a timestamp."""
    response = client.get("/health")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "SentinelOps Backend"
    assert "timestamp" in data


def test_system_info() -> None:
    """Verify GET /api/v1/system/info returns basic application metadata."""
    response = client.get("/api/v1/system/info")
    assert response.status_code == 200

    data = response.json()
    assert data["application"] == "SentinelOps"
    assert data["version"] == "0.1.0"
    assert "environment" in data
    assert data["phase"] == "Phase 1 - Backend Foundation"


def test_not_found_error_handler() -> None:
    """Verify unknown routes return the standardized error response."""
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    data = response.json()
    assert data["status_code"] == 404
    assert "detail" in data
