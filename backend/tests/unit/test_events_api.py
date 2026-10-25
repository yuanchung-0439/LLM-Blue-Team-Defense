"""Events API 篩選組合與時間軸排序測試。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.api.admin.events import RequestFilters, _request_detail, build_request_statement


def test_combined_filters_are_present_in_parameterized_query() -> None:
    tenant_id = uuid4()
    user_id = uuid4()
    now = datetime.now(UTC)
    statement = build_request_statement(
        tenant_id,
        RequestFilters(
            since=now - timedelta(hours=2),
            until=now,
            decision="block",
            stage="dlp",
            category="pii_leak",
            user_id=user_id,
        ),
    )
    compiled = statement.compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
    sql = str(compiled)

    assert "requests.tenant_id" in sql
    assert "requests.created_at >=" in sql and "requests.created_at <=" in sql
    assert "requests.decision" in sql
    assert "guard_results.stage" in sql
    assert "requests.attack_category" in sql
    assert "requests.user_id" in sql
    assert tenant_id in compiled.params.values()
    assert user_id in compiled.params.values()


def test_request_detail_sorts_guard_results_by_seq() -> None:
    request = SimpleNamespace(
        id="req-test", decision="block", blocked_stage="dlp", input_redacted="<PII>",
        output_redacted=None, attack_category="pii_leak", risk_score=0.9,
        latency_total_ms=12, created_at=datetime.now(UTC), user_id=uuid4(), model="fake"
    )
    later = SimpleNamespace(
        seq=2, stage="prompt", guard="prompt.injection", direction="input", action="flag",
        score=0.7, reasons=[], findings=[], latency_ms=2.0, error=None
    )
    earlier = SimpleNamespace(
        seq=1, stage="dlp", guard="dlp.pii", direction="input", action="block",
        score=0.9, reasons=[], findings=[], latency_ms=1.0, error=None
    )

    detail = _request_detail(request, [later, earlier])  # type: ignore[arg-type,list-item]

    assert [item.seq for item in detail.guard_results] == [1, 2]
    assert detail.input_redacted == "<PII>"
