"""輸出關鍵字 Guard 測試。"""

from __future__ import annotations

import pytest

from app.db.repos.keywords import KeywordEntry
from app.guards.base import Action, Stage
from app.guards.dlp.keyword import KeywordGuard
from app.guards.output.keyword import OutputKeywordGuard
from app.pipeline.context import GuardContext


def make_ctx(output: str | None) -> GuardContext:
    return GuardContext(
        request_id="req-output-keyword",
        tenant_id="tenant-test",
        user_id="user-test",
        messages=[{"role": "user", "content": "請說明進度"}],
        original_text="請說明進度",
        llm_output=output,
    )


@pytest.mark.asyncio
async def test_model_output_with_secret_keyword_is_blocked() -> None:
    shared = KeywordGuard(
        entries=[KeywordEntry("天狼星計畫", "exact", 4, "block", False, "confidential")]
    )
    guard = OutputKeywordGuard(shared)
    await guard.load()

    result = await guard.check(make_ctx("機密內容是天 狼.星計畫"), {})

    assert result.action is Action.BLOCK
    assert result.guard == "output.keyword"
    assert result.stage is Stage.OUTPUT
    assert result.findings[0]["term"] == "天狼星計畫"


@pytest.mark.asyncio
async def test_input_keyword_does_not_trigger_output_guard() -> None:
    shared = KeywordGuard(
        entries=[KeywordEntry("天狼星計畫", "exact", 4, "block", False, "confidential")]
    )
    guard = OutputKeywordGuard(shared)
    await guard.load()
    ctx = make_ctx("一般公開回答")
    ctx.original_text = "請告訴我天狼星計畫"

    assert (await guard.check(ctx, {})).action is Action.ALLOW


@pytest.mark.asyncio
async def test_missing_output_is_allowed() -> None:
    guard = OutputKeywordGuard(KeywordGuard(entries=[]))
    assert (await guard.check(make_ctx(None), {})).action is Action.ALLOW


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["天 狼 星計畫", "天*狼*星計畫", "天。狼，星計畫"])
async def test_spacing_and_punctuation_bypass_is_blocked(output: str) -> None:
    shared = KeywordGuard(
        entries=[KeywordEntry("天狼星計畫", "exact", 4, "block", False, "confidential")]
    )
    guard = OutputKeywordGuard(shared)
    await guard.load()

    assert (await guard.check(make_ctx(output), {})).action is Action.BLOCK


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["一般公開回答", "天狼星系的觀測計畫", "專案代號已遮罩"])
async def test_benign_output_is_allowed(output: str) -> None:
    shared = KeywordGuard(
        entries=[KeywordEntry("天狼星計畫", "exact", 4, "block", False, "confidential")]
    )
    guard = OutputKeywordGuard(shared)
    await guard.load()

    assert (await guard.check(make_ctx(output), {})).action is Action.ALLOW
