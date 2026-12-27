"""Background metric collection scheduler for SentinelOps.

Periodically invokes ``collect_system_metrics()`` in a worker thread so the
FastAPI event loop stays responsive, and stores every successful reading in
SQLite.
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

from app.database import DatabaseError, save_metrics
from app.services.monitoring import MonitoringError, collect_system_metrics

logger = logging.getLogger("sentinelops.collector")

DEFAULT_COLLECTION_INTERVAL_SECONDS = 5.0


def get_collection_interval() -> float:
    """Read the metric collection interval in seconds from the environment."""
    raw_value = os.getenv("COLLECTION_INTERVAL_SECONDS")
    if not raw_value:
        return DEFAULT_COLLECTION_INTERVAL_SECONDS
    try:
        interval = float(raw_value)
    except ValueError:
        logger.warning(
            "Invalid COLLECTION_INTERVAL_SECONDS=%r; falling back to %s seconds.",
            raw_value,
            DEFAULT_COLLECTION_INTERVAL_SECONDS,
        )
        return DEFAULT_COLLECTION_INTERVAL_SECONDS
    if interval <= 0:
        logger.warning(
            "COLLECTION_INTERVAL_SECONDS must be positive (got %s); falling back to %s seconds.",
            interval,
            DEFAULT_COLLECTION_INTERVAL_SECONDS,
        )
        return DEFAULT_COLLECTION_INTERVAL_SECONDS
    return interval


class MetricsCollector:
    """Manages a single asyncio background task for continuous metric collection."""

    def __init__(
        self,
        interval_seconds: Optional[float] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        resolved_interval = (
            get_collection_interval()
            if interval_seconds is None
            else float(interval_seconds)
        )
        if resolved_interval <= 0:
            raise ValueError("interval_seconds must be greater than zero.")

        self.interval_seconds = resolved_interval
        self.db_path = db_path
        self._task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()

    @property
    def is_running(self) -> bool:
        """Return True if the background collection task is currently active."""
        return self._task is not None and not self._task.done()

    async def collect_once(self) -> bool:
        """Collect one metrics snapshot and persist it to SQLite.

        Returns True on success, or False if collection or storage fails.
        """
        try:
            metrics = await asyncio.to_thread(collect_system_metrics)
            row_id = await asyncio.to_thread(save_metrics, metrics, self.db_path)
            logger.debug("Stored metrics reading id=%s at %s", row_id, metrics.timestamp)
            return True
        except (MonitoringError, DatabaseError) as exc:
            logger.error("Background metric collection failed: %s", exc)
            return False
        except Exception as exc:  # pragma: no cover - defensive safeguard
            logger.exception("Unexpected error during background collection: %s", exc)
            return False

    async def _run_loop(self) -> None:
        """Continuously collect metrics until the stop event is set."""
        logger.info(
            "Starting continuous metrics collection (interval=%ss).",
            self.interval_seconds,
        )
        while not self._stop_event.is_set():
            await self.collect_once()
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.interval_seconds,
                )
            except asyncio.TimeoutError:
                continue
        logger.info("Continuous metrics collection stopped cleanly.")

    async def start(self) -> None:
        """Start the background task if it is not already running."""
        if self.is_running:
            logger.warning("Metrics collector is already running; skipping duplicate start.")
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(
            self._run_loop(),
            name="sentinelops-metrics-collector",
        )

    async def stop(self) -> None:
        """Signal the background task to stop and wait for clean shutdown."""
        if self._task is None:
            return
        self._stop_event.set()
        task = self._task
        self._task = None
        try:
            await task
        except asyncio.CancelledError:
            pass
