"""SQLite database module for historical infrastructure metrics storage.

Uses Python's built-in sqlite3 module with parameterized queries to persist
and retrieve SentinelOps system metrics snapshots.
"""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
from typing import List, Optional

from pydantic import BaseModel, Field

from app.services.monitoring import SystemMetrics

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "sentinelops.db"
MAX_HISTORY_LIMIT = 1000
DEFAULT_HISTORY_LIMIT = 100


class DatabaseError(RuntimeError):
    """Raised when a SQLite database operation fails."""


class HistoricalMetricRecord(BaseModel):
    """Stored system metrics row returned by the historical metrics API."""

    id: int = Field(..., ge=1)
    timestamp: str
    cpu_usage_percent: float = Field(..., ge=0.0, le=100.0)
    memory_usage_percent: float = Field(..., ge=0.0, le=100.0)
    memory_total_bytes: int = Field(..., ge=0)
    memory_used_bytes: int = Field(..., ge=0)
    memory_available_bytes: int = Field(..., ge=0)
    disk_path: str
    disk_usage_percent: float = Field(..., ge=0.0, le=100.0)
    disk_total_bytes: int = Field(..., ge=0)
    disk_used_bytes: int = Field(..., ge=0)
    disk_free_bytes: int = Field(..., ge=0)


def get_db_path() -> Path:
    """Return the configured SQLite database path."""
    raw_path = os.getenv("DATABASE_PATH")
    if raw_path and raw_path.strip():
        return Path(raw_path.strip()).expanduser()
    return DEFAULT_DB_PATH


def init_db(db_path: Optional[Path] = None) -> Path:
    """Create the SQLite database file and system_metrics table if missing.

    Args:
        db_path: Optional override path for the SQLite database file.

    Returns:
        The resolved database file path.
    """
    target_path = Path(db_path) if db_path is not None else get_db_path()
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(target_path)) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS system_metrics (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        cpu_usage_percent REAL NOT NULL,
                        memory_usage_percent REAL NOT NULL,
                        memory_total_bytes INTEGER NOT NULL,
                        memory_used_bytes INTEGER NOT NULL,
                        memory_available_bytes INTEGER NOT NULL,
                        disk_path TEXT NOT NULL,
                        disk_usage_percent REAL NOT NULL,
                        disk_total_bytes INTEGER NOT NULL,
                        disk_used_bytes INTEGER NOT NULL,
                        disk_free_bytes INTEGER NOT NULL
                    )
                    """
                )
        return target_path
    except (OSError, sqlite3.Error) as exc:
        raise DatabaseError(f"Failed to initialize database: {exc}") from exc


def save_metrics(metrics: SystemMetrics, db_path: Optional[Path] = None) -> int:
    """Insert a single SystemMetrics snapshot into the system_metrics table.

    Args:
        metrics: Validated SystemMetrics instance to persist.
        db_path: Optional override path for the SQLite database file.

    Returns:
        The auto-incremented row ID of the inserted record.
    """
    target_path = Path(db_path) if db_path is not None else get_db_path()
    try:
        with closing(sqlite3.connect(target_path)) as conn:
            with conn:
                cursor = conn.execute(
                    """
                    INSERT INTO system_metrics (
                        timestamp,
                        cpu_usage_percent,
                        memory_usage_percent,
                        memory_total_bytes,
                        memory_used_bytes,
                        memory_available_bytes,
                        disk_path,
                        disk_usage_percent,
                        disk_total_bytes,
                        disk_used_bytes,
                        disk_free_bytes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        metrics.timestamp,
                        metrics.cpu_usage_percent,
                        metrics.memory.usage_percent,
                        metrics.memory.total_bytes,
                        metrics.memory.used_bytes,
                        metrics.memory.available_bytes,
                        metrics.disk.path,
                        metrics.disk.usage_percent,
                        metrics.disk.total_bytes,
                        metrics.disk.used_bytes,
                        metrics.disk.free_bytes,
                    ),
                )
                return int(cursor.lastrowid)
    except sqlite3.Error as exc:
        raise DatabaseError(f"Failed to save metrics record: {exc}") from exc


def get_metrics_history(
    limit: int = DEFAULT_HISTORY_LIMIT,
    db_path: Optional[Path] = None,
) -> List[HistoricalMetricRecord]:
    """Retrieve the latest stored metrics records in chronological order.

    Args:
        limit: Number of most recent records to return (1 to 1000).
        db_path: Optional override path for the SQLite database file.

    Returns:
        A list of :class:`HistoricalMetricRecord` ordered oldest first.
        Returns an empty list if no records exist.
    """
    if limit < 1 or limit > MAX_HISTORY_LIMIT:
        raise ValueError(
            f"limit must be between 1 and {MAX_HISTORY_LIMIT}, got {limit}."
        )

    target_path = Path(db_path) if db_path is not None else get_db_path()
    try:
        with closing(sqlite3.connect(target_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT
                    id,
                    timestamp,
                    cpu_usage_percent,
                    memory_usage_percent,
                    memory_total_bytes,
                    memory_used_bytes,
                    memory_available_bytes,
                    disk_path,
                    disk_usage_percent,
                    disk_total_bytes,
                    disk_used_bytes,
                    disk_free_bytes
                FROM (
                    SELECT * FROM system_metrics
                    ORDER BY id DESC
                    LIMIT ?
                )
                ORDER BY id ASC
                """,
                (limit,),
            ).fetchall()
            return [HistoricalMetricRecord(**dict(row)) for row in rows]
    except sqlite3.Error as exc:
        raise DatabaseError(f"Failed to retrieve metrics history: {exc}") from exc
