"""請求與防禦結果稽核寫入測試。"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.guards.base import Action, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.services.audit import persist


class CaptureSession:
    """保留批次寫入物件的最小 AsyncSession 替身。"""

    def __init__(self) -> None:
        self.rows: list[object] = []
        self.commits = 0

    def add(self, row: object) -> None:
        self.rows.append(row)

    def add_all(self, rows: list[object]) -> None:
        self.rows.extend(rows)

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("不應回滾")


@pytest.mark.asyncio
async def test_persist_stores_only_redacted_input_hash_and_batch_rows() -> None:
    tenant_id = uuid4()
    user_id = uuid4()
    original = "我的假身分證是 T290665374"
    redacted = "我的假身分證是 <TW_ID_NUMBER>"
    ctx = GuardContext(
        request_id="req_audit_test",
        tenant_id=str(tenant_id),
        user_id=str(user_id),
        messages=[{"role": "user", "content": original}],
        original_text=original,
        policy=SimpleNamespace(version=1, id=None),
    )
    ctx.set_current_text(Stage.DLP, redacted, guard="dlp.pii")
    ctx.results = [
        GuardResult(
            guard="dlp.pii",
            stage=Stage.DLP,
            action=Action.SANITIZE,
            reasons=["TW_ID_NUMBER@7-17"],
            findings=[{"entity": "TW_ID_NUMBER", "start": 7, "end": 17, "hash": "abc"}],
            latency_ms=3.5,
            seq=0,
        ),
        GuardResult(
            guard="prompt.injection",
            stage=Stage.PROMPT,
            action=Action.BLOCK,
            reasons=["prompt_injection"],
            latency_ms=2.0,
            seq=1,
        ),
    ]
    session = CaptureSession()

    await persist(ctx, session=session)  # type: ignore[arg-type]

    serialized = " ".join(str(row.__dict__) for row in session.rows)
    request: Any = session.rows[0]
    assert original not in serialized
    assert request.input_redacted == redacted
    assert request.input_hash == hashlib.sha256(original.encode()).hexdigest()
    assert request.decision == "block"
    assert len(session.rows) == 4  # request + 2 guard results + security event
    assert session.commits == 1


@pytest.mark.asyncio
async def test_flag_also_creates_security_event() -> None:
    ctx = GuardContext(
        request_id="req_audit_flag",
        tenant_id=str(uuid4()),
        user_id=str(uuid4()),
        messages=[{"role": "user", "content": "一般文字"}],
        original_text="一般文字",
    )
    ctx.results = [
        GuardResult(
            guard="input.rules",
            stage=Stage.INPUT,
            action=Action.FLAG,
            reasons=["suspicious"],
            seq=0,
        )
    ]
    session = CaptureSession()

    await persist(ctx, session=session)  # type: ignore[arg-type]

    assert len(session.rows) == 3
    event: Any = session.rows[-1]
    assert event.severity == "medium"
