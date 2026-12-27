"""Infrastructure monitoring service using psutil.

Collects host CPU, RAM, and disk utilization metrics in a structured,
validated format for the SentinelOps monitoring API.
"""

from datetime import datetime, timezone
import os
from typing import Optional

import psutil
from pydantic import BaseModel, Field, ValidationError


class MonitoringError(RuntimeError):
    """Raised when system metrics cannot be collected or validated."""


class MemoryMetrics(BaseModel):
    """RAM utilization metrics in bytes and percentage."""

    usage_percent: float = Field(..., ge=0.0, le=100.0, examples=[62.5])
    total_bytes: int = Field(..., ge=0, examples=[17179869184])
    used_bytes: int = Field(..., ge=0, examples=[10737418240])
    available_bytes: int = Field(..., ge=0, examples=[6442450944])


class DiskMetrics(BaseModel):
    """Disk utilization metrics for a target filesystem path."""

    path: str = Field(..., examples=["/"])
    usage_percent: float = Field(..., ge=0.0, le=100.0, examples=[48.2])
    total_bytes: int = Field(..., ge=0, examples=[500107862016])
    used_bytes: int = Field(..., ge=0, examples=[241051989491])
    free_bytes: int = Field(..., ge=0, examples=[259055872525])


class SystemMetrics(BaseModel):
    """Snapshot of host infrastructure metrics with a UTC timestamp."""

    timestamp: str = Field(..., examples=["2026-12-27T05:34:10+00:00"])
    cpu_usage_percent: float = Field(..., ge=0.0, le=100.0, examples=[23.4])
    memory: MemoryMetrics
    disk: DiskMetrics


def get_default_disk_path() -> str:
    """Return the default root path for the current operating system."""
    return os.path.abspath(os.sep)


def collect_system_metrics(disk_path: Optional[str] = None) -> SystemMetrics:
    """Collect CPU, RAM, and disk metrics using psutil.

    Args:
        disk_path: Optional filesystem path to inspect for disk usage.
            Defaults to the OS root path (for example ``/`` or ``C:\\``).

    Returns:
        A validated :class:`SystemMetrics` instance.

    Raises:
        MonitoringError: If metrics cannot be read from the operating system
            or fail schema validation.
    """
    target_path = get_default_disk_path() if disk_path is None else disk_path.strip()
    if not target_path:
        raise MonitoringError("Disk path must be a non-empty string.")

    try:
        cpu_percent = float(psutil.cpu_percent(interval=0.1))
        virtual_mem = psutil.virtual_memory()
        disk_usage = psutil.disk_usage(target_path)

        return SystemMetrics(
            timestamp=datetime.now(timezone.utc).isoformat(),
            cpu_usage_percent=cpu_percent,
            memory=MemoryMetrics(
                usage_percent=float(virtual_mem.percent),
                total_bytes=int(virtual_mem.total),
                used_bytes=int(virtual_mem.used),
                available_bytes=int(virtual_mem.available),
            ),
            disk=DiskMetrics(
                path=target_path,
                usage_percent=float(disk_usage.percent),
                total_bytes=int(disk_usage.total),
                used_bytes=int(disk_usage.used),
                free_bytes=int(disk_usage.free),
            ),
        )
    except (psutil.Error, OSError, ValueError, ValidationError) as exc:
        raise MonitoringError(f"Failed to collect system metrics: {exc}") from exc
