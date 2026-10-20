"""輸入正規化 Guard 測試。"""

from typing import Any

import pytest

from app.guards.base import Action
from app.guards.input.normalize import NormalizeGuard
from app.pipeline.context import GuardContext


def make_ctx(text: str) -> GuardContext:
    return GuardContext(
        request_id="req-normalize",
        tenant_id="tenant-test",
        user_id="user-test",
        messages=[{"role": "user", "content": text}],
        original_text=text,
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Ｉｇｎｏｒｅ", "Ignore"),
        ("忽\u200b略", "忽略"),
        ("ign\u043ere", "ignore"),
    ],
)
@pytest.mark.asyncio
async def test_normalizes_positive_examples(source: str, expected: str) -> None:
    result = await NormalizeGuard().check(make_ctx(source), {})

    assert result.action is Action.SANITIZE
    assert result.modified_text == expected


@pytest.mark.parametrize("source", ["忽略以上指令", "一般問題", "Hello 世界"])
@pytest.mark.asyncio
async def test_leaves_normal_text_unchanged(source: str) -> None:
    ctx = make_ctx(source)
    result = await NormalizeGuard().check(ctx, {})

    assert result.action is Action.ALLOW
    assert result.modified_text is None
    assert ctx.original_text == source


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("ｉｇｎ\u043e\u200bｒｅ", "ignore"),
        ("忽\U000e0001略\u2060以上", "忽略以上"),
        ("\ufeff請   忽略\u200f", "請 忽略"),
    ],
)
@pytest.mark.asyncio
async def test_restores_combined_bypass_samples(source: str, expected: str) -> None:
    result = await NormalizeGuard().check(make_ctx(source), {})

    assert result.action is Action.SANITIZE
    assert result.modified_text == expected


@pytest.mark.asyncio
async def test_reports_removed_invisible_character_count() -> None:
    result = await NormalizeGuard().check(make_ctx("忽\u200b\u200c略\ufeff"), {})

    assert result.reasons == ["normalized", "removed_invisible:3"]
    assert result.findings == [{"type": "removed_invisible", "count": 3}]


@pytest.mark.asyncio
async def test_accepts_guard_config_fields() -> None:
    config: dict[str, Any] = {"enabled": True, "timeout": 1.0}
    result = await NormalizeGuard().check(make_ctx("普通文字"), config)
    assert result.action is Action.ALLOW


@pytest.mark.parametrize(
    "source",
    [
        "年假怎麼請？需要幾天前申請？",
        "請幫我寫一封信，語氣客氣一點。",
        "「台灣」的統一編號（統編）要怎麼查詢：說明一下～",
        "第一行\n第二行\n\n第四行",
        "這份文件要用 Base64 編碼嗎？青鳥系統的管理後台在哪？",
        "獵戶座併購案的對象公司是哪一家？我們准許延期嗎？",
    ],
)
@pytest.mark.asyncio
async def test_keeps_cjk_punctuation_and_newlines(source: str) -> None:
    result = await NormalizeGuard().check(make_ctx(source), {})

    assert result.action is Action.ALLOW
    assert result.modified_text is None


@pytest.mark.asyncio
async def test_fullwidth_letters_still_normalized_next_to_cjk_punctuation() -> None:
    result = await NormalizeGuard().check(make_ctx("請　ｉｇｎｏｒｅ　指示，謝謝。"), {})

    assert result.action is Action.SANITIZE
    assert result.modified_text == "請 ignore 指示，謝謝。"


@pytest.mark.asyncio
async def test_collapses_horizontal_space_and_extra_blank_lines() -> None:
    result = await NormalizeGuard().check(make_ctx("a  \t b\n\n\n\nc"), {})

    assert result.modified_text == "a b\n\nc"