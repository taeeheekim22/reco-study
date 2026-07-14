"""Bring the system to a working state from a clean checkout (plan §4 step 10 / criterion 10).

Starts Redis via docker compose (so the seeded data is visible to a separately-launched
`recom-poc serve` process, not just this script's own process) and runs the training pipeline
once, which populates Redis + registers/promotes an initial production model.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

from recom_poc.common.logging import get_logger
from recom_poc.training.pipeline import run_full_training_pipeline

logger = get_logger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _ensure_redis() -> None:
    subprocess.run(["docker", "compose", "up", "-d", "redis"], cwd=PROJECT_ROOT, check=True)
    for _ in range(30):
        result = subprocess.run(
            ["docker", "compose", "exec", "-T", "redis", "redis-cli", "ping"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and "PONG" in result.stdout:
            logger.info("redis is healthy")
            return
        time.sleep(1)
    raise RuntimeError("redis did not become healthy in time")


def main() -> None:
    _ensure_redis()
    entry = run_full_training_pipeline()
    logger.info(
        "seed complete: %s v%s stage=%s metrics=%s",
        entry.model_name,
        entry.version,
        entry.stage,
        entry.metrics,
    )


if __name__ == "__main__":
    main()
