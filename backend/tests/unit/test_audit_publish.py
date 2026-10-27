"""稽核寫入後發布即時事件。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.guards.base import Action, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.services import audit


class FakeSession:
    def add(self, _row: object) -> None:
        return None

    async def flush(self) -> None:
        return None

    def add_all(self, _rows: list[object]) -> None:
        return None

    async def commit(self) -> None:
        return None


def make_context(action: Action) -> GuardContext:
    tenant_id = str(uuid4())
    ctx = GuardContext(
        request_id="req-stream",
        tenant_id=tenant_id,
        user_id=str(uuid4()),
        messages=[],
        original_text="假測試資料",
    )
    ctx.results.append(
        GuardResult(
            guard="input.test",
            stage=Stage.INPUT,
            action=action,
            reasons=["injection"],
        )
    )
    return ctx


@pytest.mark.parametrize("action", [Action.BLOCK, Action.FLAG])
@pytest.mark.asyncio
async def test_persist_publishes_block_and_flag_after_commit(
    action: Action, monkeypatch: pytest.MonkeyPatch
) -> None:
    published: list[dict[str, object]] = []

    async def capture(payload: dict[str, object]) -> None:
        published.append(payload)

    monkeypatch.setattr(audit, "_publish_event", capture)
    ctx = make_context(action)

    await audit.persist(ctx, session=FakeSession())  # type: ignore[arg-type]

    assert published == [
        {
            "request_id": "req-stream",
            "tenant_id": ctx.tenant_id,
            "decision": action.value,
            "stage": "input",
            "guard": "input.test",
            "category": "injection",
            "severity": "high" if action is Action.BLOCK else "medium",
        }
    ]


@pytest.mark.asyncio
async def test_persist_does_not_publish_allow(monkeypatch: pytest.MonkeyPatch) -> None:
    published: list[dict[str, object]] = []

    async def capture(payload: dict[str, object]) -> None:
        published.append(payload)

    monkeypatch.setattr(audit, "_publish_event", capture)

    await audit.persist(make_context(Action.ALLOW), session=FakeSession())  # type: ignore[arg-type]

    assert published == []
