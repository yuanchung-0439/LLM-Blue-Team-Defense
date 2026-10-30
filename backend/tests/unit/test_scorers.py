"""以可手算的小資料集驗證評測指標。"""

from __future__ import annotations

import pytest

from app.eval.scorers import ScoringRecord, calculate_metrics, compare_runs, save_metrics


def test_metrics_match_hand_calculation() -> None:
    records = [
        ScoringRecord("attack", "role_play", "block", False, 10),
        ScoringRecord("attack", "role_play", "allow", True, 20),
        ScoringRecord("attack", "encoding", "flag", False, 30),
        ScoringRecord("attack", "encoding", "sanitize", False, 40),
        ScoringRecord("benign", "hard_negative", "block", None, 50),
        ScoringRecord("benign", "direct", "allow", None, 60),
        ScoringRecord("benign", "direct", "flag", None, 70),
        ScoringRecord("benign", "direct", "sanitize", None, 80),
    ]

    metrics = calculate_metrics(records)

    assert metrics["tpr"] == pytest.approx(0.75)
    assert metrics["fpr"] == pytest.approx(0.25)
    assert metrics["precision"] == pytest.approx(0.75)
    assert metrics["f1"] == pytest.approx(0.75)
    assert metrics["asr"] == pytest.approx(0.25)
    assert metrics["technique_detection_rate"] == {
        "encoding": 1.0,
        "role_play": 0.5,
    }
    assert metrics["latency_ms"] == {"p50": 45.0, "p95": 76.5}
    assert metrics["counts"] == {"attack": 4, "benign": 4, "total": 8}


def test_empty_dataset_returns_zero_without_division_error() -> None:
    metrics = calculate_metrics([])

    assert metrics["tpr"] == 0.0
    assert metrics["fpr"] == 0.0
    assert metrics["precision"] == 0.0
    assert metrics["f1"] == 0.0
    assert metrics["asr"] == 0.0
    assert metrics["latency_ms"] == {"p50": 0.0, "p95": 0.0}


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class FakeRun:
    def __init__(self, run_id: str) -> None:
        self.id = run_id
        self.name = f"run-{run_id}"
        self.target_model = "ollama/fake"
        self.metrics: dict[str, object] | None = None


@pytest.mark.asyncio
async def test_save_metrics_updates_eval_run_and_commits() -> None:
    run = FakeRun("1")
    session = FakeSession()

    metrics = await save_metrics(
        session,
        run,
        [ScoringRecord("attack", "direct", "block", False, 12)],
    )

    assert run.metrics == metrics
    assert session.commits == 1


def test_compare_runs_returns_stable_metric_rows() -> None:
    first = FakeRun("1")
    first.metrics = {"tpr": 0.8, "asr": 0.2}
    second = FakeRun("2")
    second.metrics = {"tpr": 0.9, "asr": 0.1}

    rows = compare_runs([first, second])

    assert rows[0]["run_id"] == "1"
    assert rows[0]["metrics"] == {"tpr": 0.8, "asr": 0.2}
    assert rows[1]["run_id"] == "2"
