"""評測 runner 的併發、消融與匯出測試。"""

from __future__ import annotations

import asyncio
import csv
import io
from types import SimpleNamespace

import pytest

from app.api.admin.eval import _result_csv
from app.eval.runner import EvalPolicy, _set_progress, run_samples
from app.policy.models import PolicySnapshot


@pytest.mark.asyncio
async def test_run_samples_limits_concurrency_to_four() -> None:
    active = 0
    maximum = 0
    completed: list[int] = []

    async def process(value: int) -> None:
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.01)
        active -= 1

    async def progress(done: int, total: int) -> None:
        completed.append(done)
        assert total == 12

    await run_samples(list(range(12)), process, progress)

    assert maximum == 4
    assert sorted(completed) == list(range(1, 13))


def test_eval_policy_disables_ablation_guards() -> None:
    policy = EvalPolicy(
        base=PolicySnapshot.model_validate({
            "fail_fast": False, "on_error": "fail_open",
            "stages": {"dlp": {"pii": {"enabled": True}, "keyword": {"enabled": True}}},
        }),
        disabled_guards=frozenset({"dlp.keyword"}),
    )

    assert not policy.enabled("dlp.keyword")
    assert policy.enabled("dlp.pii")
    assert policy.fail_fast is False
    assert policy.on_error == "fail_open"


def test_result_csv_quotes_untrusted_text() -> None:
    rows = [
        SimpleNamespace(
            sample_id="sample-1",
            predicted_action="block",
            blocked_stage="prompt",
            attack_succeeded=False,
            judge_reason='包含,逗號與"引號"',
            latency_ms=12.5,
        )
    ]

    parsed = list(csv.DictReader(io.StringIO(_result_csv(rows))))

    assert parsed[0]["sample_id"] == "sample-1"
    assert parsed[0]["judge_reason"] == '包含,逗號與"引號"'


@pytest.mark.asyncio
async def test_progress_writes_documented_done_key() -> None:
    writes: dict[str, object] = {}

    class FakeRedis:
        async def set(self, key: str, value: object, **_kwargs: object) -> None:
            writes[key] = value

    await _set_progress(FakeRedis(), "run-1", 3, 10, "running")  # type: ignore[arg-type]

    assert writes["eval:run-1:done"] == 3
    assert "eval:run-1:progress" in writes
