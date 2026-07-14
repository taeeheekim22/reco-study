"""Retrain scheduler (plan §... TRAIN doc §5): cron / data-freshness / perf-degradation
triggers, each funneling into the same training pipeline, guarded by a run-lock so retrains
never overlap (source doc guardrail: "동시 실행 방지(락)").
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from recom_poc.common.logging import get_logger
from recom_poc.stores.model_registry import RegistryEntry
from recom_poc.training.pipeline import run_full_training_pipeline

logger = get_logger(__name__)


class RetrainScheduler:
    def __init__(
        self,
        min_interval_s: float = 0.0,
        train_fn: Callable[[], RegistryEntry] = run_full_training_pipeline,
    ) -> None:
        self._lock = threading.Lock()
        self._last_run_at: float | None = None
        self.min_interval_s = min_interval_s
        self._train_fn = train_fn
        self._scheduler = BackgroundScheduler()
        self.run_count = 0

    def trigger_manual(self) -> bool:
        """On-demand admin/CLI trigger (온디맨드)."""
        return self._try_run()

    def trigger_cron(self) -> bool:
        """Periodic trigger (정기·시간 기반)."""
        return self._try_run()

    def trigger_data_freshness(self, new_interactions_count: int, threshold: int) -> bool:
        """New-log-volume trigger (데이터 신선도)."""
        if new_interactions_count < threshold:
            return False
        return self._try_run()

    def trigger_performance_degradation(self, current_kpi: float, kpi_threshold: float) -> bool:
        """Monitoring-KPI trigger (성능 저하 감지)."""
        if current_kpi >= kpi_threshold:
            return False
        return self._try_run()

    def _try_run(self) -> bool:
        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            logger.info("retrain skipped: another run already in progress")
            return False
        try:
            if (
                self._last_run_at is not None
                and (time.monotonic() - self._last_run_at) < self.min_interval_s
            ):
                logger.info("retrain skipped: min retrain interval not elapsed")
                return False
            self._train_fn()
            self._last_run_at = time.monotonic()
            self.run_count += 1
            return True
        finally:
            self._lock.release()

    def start_cron(self, cron_expr: str = "0 3 * * *") -> None:
        self._scheduler.add_job(self.trigger_cron, CronTrigger.from_crontab(cron_expr))
        if not self._scheduler.running:
            self._scheduler.start()

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
