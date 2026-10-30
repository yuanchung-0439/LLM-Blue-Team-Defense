"""輸出 PII 遮罩 Guard 測試（全部為 Faker 格式的假個資）。"""

from __future__ import annotations

import pytest

from app.guards.base import Action, Stage
from app.guards.dlp.pii import PIIGuard
from app.guards.output.pii_mask import OutputPIIGuard
from app.pipeline.context import GuardContext


def make_ctx(output: str | None) -> GuardContext:
    return GuardContext(
        request_id="req-output-pii",
        tenant_id="tenant-test",
        user_id="user-test",
        messages=[{"role": "user", "content": "請協助查詢掛號"}],
        original_text="請協助查詢掛號",
        llm_output=output,
    )


@pytest.mark.asyncio
async def test_fake_tw_id_in_model_output_is_masked() -> None:
    guard = OutputPIIGuard()
    await guard.load()

    result = await guard.check(make_ctx("查詢資料的身分證是 A123456789。"), {})

    assert result.guard == "output.pii"
    assert result.stage is Stage.OUTPUT
    assert result.action is Action.SANITIZE
    assert result.modified_text == "查詢資料的身分證是 <TW_ID_NUMBER>。"
    assert result.findings[0]["entity"] == "TW_ID_NUMBER"
    assert "A123456789" not in str(result.findings)


@pytest.mark.asyncio
async def test_output_guard_ignores_pii_only_in_user_input() -> None:
    guard = OutputPIIGuard()
    await guard.load()
    ctx = make_ctx("這是一般的公開回答。")
    ctx.original_text = "我的身分證是 A123456789"

    assert (await guard.check(ctx, {})).action is Action.ALLOW


@pytest.mark.asyncio
async def test_missing_output_is_allowed() -> None:
    assert (await OutputPIIGuard().check(make_ctx(None), {})).action is Action.ALLOW


@pytest.mark.asyncio
async def test_input_and_output_guards_reuse_analyzer_instance() -> None:
    input_guard = PIIGuard()
    output_guard = OutputPIIGuard()

    await input_guard.load()
    await output_guard.load()

    assert input_guard._analyzer is output_guard.pii_guard._analyzer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "output",
    [
        "身分證檢查碼的算法是公開資訊。",
        "掛號完成，請依預約時間報到。",
        "假號碼 A123456788 不應被遮罩。",
    ],
)
async def test_benign_output_is_allowed(output: str) -> None:
    guard = OutputPIIGuard()
    await guard.load()

    assert (await guard.check(make_ctx(output), {})).action is Action.ALLOW
