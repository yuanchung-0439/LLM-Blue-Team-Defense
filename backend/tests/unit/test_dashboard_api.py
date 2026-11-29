"""Dashboard API 手算聚合與時間範圍測試。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from app.api.admin.dashboard import _bucket, _range_start, dashboard_summary


class FakeResult:
    def __init__(self, row: object) -> None:
        self.row = row

    def one(self) -> object:
        return self.row


class FakeSession:
    def __init__(self, row: object) -> None:
        self.row = row

    async def execute(self, statement: object) -> FakeResult:
        del statement
        return FakeResult(self.row)


def test_range_start_uses_exact_duration() -> None:
    now = datetime(2026, 10, 21, 12, tzinfo=UTC)

    assert _range_start("1h", now) == now - timedelta(hours=1)
    assert _range_start("24h", now) == now - timedelta(hours=24)
    assert _range_start("7d", now) == now - timedelta(days=7)
    assert _range_start("30d", now) == now - timedelta(days=30)


@pytest.mark.asyncio
async def test_summary_matches_hand_calculation() -> None:
    row = SimpleNamespace(total=10, blocked=3, average_latency_ms=125.5, total_cost_usd=0.25)
    user = SimpleNamespace(tenant_id="tenant-test")

    result = await dashboard_summary(
        FakeSession(row), user, range_value="24h"  # type: ignore[arg-type]
    )

    assert result.total_requests == 10
    assert result.blocked_requests == 3
    assert result.block_rate == pytest.approx(0.3)
    assert result.average_latency_ms == pytest.approx(125.5)
    assert result.total_cost_usd == pytest.approx(0.25)


@pytest.mark.asyncio
async def test_empty_summary_avoids_division_by_zero() -> None:
    row = SimpleNamespace(total=0, blocked=0, average_latency_ms=None, total_cost_usd=None)

    result = await dashboard_summary(
        FakeSession(row),  # type: ignore[arg-type]
        SimpleNamespace(tenant_id="tenant"),  # type: ignore[arg-type]
        range_value="24h",
    )

    assert result.block_rate == 0
    assert result.average_latency_ms == 0
    assert result.total_cost_usd == 0


_pg_dialect: Any = postgresql.dialect


def test_bucket_supports_five_minute_interval() -> None:
    # Demo 現場的流量只有幾分鐘，1 小時範圍以 5 分鐘為一格。
    sql = str(_bucket("5m").compile(dialect=_pg_dialect()))
    assert "date_bin" in sql
    assert "date_trunc" in str(_bucket("1h").compile(dialect=_pg_dialect()))
