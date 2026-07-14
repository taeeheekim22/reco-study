import threading
import time

from recom_poc.training.scheduler import RetrainScheduler


def test_run_lock_prevents_concurrent_training_runs():
    """Acceptance criterion 8: only one training run executes under concurrent triggers."""
    call_count = {"n": 0}

    def fake_train():
        call_count["n"] += 1
        time.sleep(0.3)
        return None

    scheduler = RetrainScheduler(train_fn=fake_train)
    results: list[bool] = []

    def fire() -> None:
        results.append(scheduler.trigger_manual())

    t1 = threading.Thread(target=fire)
    t2 = threading.Thread(target=fire)
    t1.start()
    time.sleep(0.05)  # ensure t1 acquires the lock first
    t2.start()
    t1.join()
    t2.join()

    assert call_count["n"] == 1
    assert sorted(results) == [False, True]


def test_all_three_trigger_types_are_callable():
    """Acceptance criterion 8: cron / data-freshness / perf-degradation all callable/testable."""
    call_count = {"n": 0}

    def fake_train():
        call_count["n"] += 1
        return None

    scheduler = RetrainScheduler(train_fn=fake_train)
    assert scheduler.trigger_cron() is True
    assert scheduler.trigger_data_freshness(new_interactions_count=50, threshold=100) is False
    assert scheduler.trigger_data_freshness(new_interactions_count=150, threshold=100) is True
    assert scheduler.trigger_performance_degradation(current_kpi=0.9, kpi_threshold=0.8) is False
    assert scheduler.trigger_performance_degradation(current_kpi=0.5, kpi_threshold=0.8) is True
    assert call_count["n"] == 3
