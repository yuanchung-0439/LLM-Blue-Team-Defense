"""Runtime token 預算與 audit 指標測試。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from app.guards.base import Action, GuardResult, Stage
from app.guards.runtime.metrics import RuntimeMetricsGuard
from app.pipeline.context import GuardContext
from app.services import audit


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, int] = {}
        self.expirations: list[tuple[str, int]] = []

    async def incrby(self, key: str, amount: int) -> int:
        self.values[key] = self.values.get(key, 0) + amount
        return self.values[key]

    async def expire(self, key: str, ttl: int) -> None:
        self.expirations.append((key, ttl))


class CaptureSession:
    def __init__(self) -> None:
        self.rows: list[object] = []

    def add(self, row: object) -> None:
        self.rows.append(row)

    def add_all(self, rows: list[object]) -> None:
        self.rows.extend(rows)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None


def make_ctx() -> GuardContext:
    return GuardContext(
        request_id="req-runtime",
        tenant_id=str(uuid4()),
        user_id=str(uuid4()),
        messages=[{"role": "user", "content": "測試掛號"}],
        original_text="測試掛號",
    )


@pytest.mark.asyncio
async def test_zero_daily_budget_blocks_nonzero_usage() -> None:
    ctx = make_ctx()
    ctx.usage = {"prompt_tokens": 1, "completion_tokens": 0, "total_tokens": 1}
    guard = RuntimeMetricsGuard(
        redis_client=FakeRedis(),  # type: ignore[arg-type]
        clock=lambda: datetime(2026, 10, 21, tzinfo=UTC),
    )

    result = await guard.check(ctx, {"daily_token_budget": 0})

    assert result.action is Action.BLOCK
    assert result.reasons == ["daily_tokens:1>0"]
    assert result.findings == [
        {"type": "daily_token_budget", "limit": 0, "actual": 1}
    ]


@pytest.mark.asyncio
async def test_daily_usage_accumulates_for_same_identity() -> None:
    redis = FakeRedis()
    guard = RuntimeMetricsGuard(
        redis_client=redis,  # type: ignore[arg-type]
        clock=lambda: datetime(2026, 10, 21, tzinfo=UTC),
    )
    ctx = make_ctx()
    ctx.usage = {"total_tokens": 3}

    assert (await guard.check(ctx, {"daily_token_budget": 5})).action is Action.ALLOW
    result = await guard.check(ctx, {"daily_token_budget": 5})

    assert result.action is Action.BLOCK
    assert result.findings[0]["actual"] == 6


@pytest.mark.asyncio
async def test_audit_records_latency_tokens_and_zero_local_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_publish(_payload: dict[str, object]) -> None:
        return None

    monkeypatch.setattr(audit, "_publish_event", no_publish)
    ctx = make_ctx()
    ctx.usage = {
        "prompt_tokens": 12,
        "completion_tokens": 8,
        "latency_ms": 31,
        "latency_total_ms": 47,
    }
    ctx.results = [
        GuardResult(
            guard="input.test",
            stage=Stage.INPUT,
            action=Action.ALLOW,
            latency_ms=4.4,
        )
    ]
    session = CaptureSession()

    await audit.persist(
        ctx,
        session=session,  # type: ignore[arg-type]
        model="ollama/llama3.1:8b",
    )

    request: Any = session.rows[0]
    assert request.latency_guard_ms == 4
    assert request.latency_llm_ms == 31
    assert request.latency_total_ms == 47
    assert request.prompt_tokens == 12
    assert request.completion_tokens == 8
    assert request.cost_usd == Decimal("0")


@pytest.mark.asyncio
async def test_audit_uses_supplied_remote_model_cost() -> None:
    ctx = make_ctx()
    ctx.usage = {"cost_usd": "0.00125"}
    session = CaptureSession()

    await audit.persist(ctx, session=session, model="openai/gpt-test")  # type: ignore[arg-type]

    request: Any = session.rows[0]
    assert request.cost_usd == Decimal("0.00125")


@pytest.mark.asyncio
async def test_pipeline_run_output_executes_runtime_stage() -> None:
    """整合：Runtime 層接在 Output 之後（executor.OUTPUT_STAGES），預算 0 時整體決策為 BLOCK。"""
    from app.pipeline.executor import Pipeline
    from app.policy.defaults import BALANCED
    from app.policy.models import PolicySnapshot

    data = BALANCED.to_storage()
    data["stages"] = {"runtime": {"metrics": {"enabled": True, "daily_token_budget": 0}}}
    policy = PolicySnapshot.model_validate(data)
    guard = RuntimeMetricsGuard(redis_client=FakeRedis())  # type: ignore[arg-type]
    ctx = make_ctx()
    ctx.usage = {"total_tokens": 5}

    decision = await Pipeline({Stage.RUNTIME: [guard]}, policy).run_output(ctx)

    assert decision.action is Action.BLOCK and decision.guard == "runtime.metrics"
