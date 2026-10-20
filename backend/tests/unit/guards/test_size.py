"""輸入大小限制 Guard 測試。"""

import pytest

from app.guards.base import Action, Stage
from app.guards.input.size import SizeGuard
from app.pipeline.context import GuardContext


def make_ctx(text: str, *, message_count: int = 1) -> GuardContext:
    return GuardContext(
        request_id="req-size",
        tenant_id="tenant-test",
        user_id="user-test",
        messages=[{"role": "user", "content": text} for _ in range(message_count)],
        original_text=text,
    )


@pytest.mark.parametrize(
    ("text", "message_count", "config", "reason"),
    [
        ("12345", 1, {"max_characters": 4}, "characters:5>4"),
        ("one two three", 1, {"max_tokens": 2}, "tokens:"),
        ("短訊息", 3, {"max_messages": 2}, "messages:3>2"),
    ],
)
@pytest.mark.asyncio
async def test_blocks_each_exceeded_limit(
    text: str,
    message_count: int,
    config: dict[str, int],
    reason: str,
) -> None:
    result = await SizeGuard().check(make_ctx(text, message_count=message_count), config)

    assert result.action is Action.BLOCK
    assert any(item.startswith(reason) for item in result.reasons)


@pytest.mark.parametrize(
    ("text", "message_count"),
    [("", 1), ("一般問題", 2), ("hello world", 3)],
)
@pytest.mark.asyncio
async def test_allows_content_within_limits(text: str, message_count: int) -> None:
    result = await SizeGuard().check(
        make_ctx(text, message_count=message_count),
        {"max_characters": 100, "max_tokens": 100, "max_messages": 3},
    )

    assert result.action is Action.ALLOW
    assert result.reasons == []


@pytest.mark.parametrize(
    ("text", "message_count", "config", "expected_prefix"),
    [
        ("😀" * 5, 1, {"max_tokens": 5}, "tokens:"),
        ("a\u200b" * 5, 1, {"max_characters": 9}, "characters:"),
        ("x", 4, {"max_messages": 3}, "messages:"),
    ],
)
@pytest.mark.asyncio
async def test_bypass_samples_still_count_toward_limits(
    text: str,
    message_count: int,
    config: dict[str, int],
    expected_prefix: str,
) -> None:
    result = await SizeGuard().check(make_ctx(text, message_count=message_count), config)
    assert result.action is Action.BLOCK
    assert any(reason.startswith(expected_prefix) for reason in result.reasons)


@pytest.mark.asyncio
async def test_uses_current_normalized_text() -> None:
    ctx = make_ctx("ａｂｃｄ")
    ctx.set_current_text(Stage.INPUT, "abcd", guard="input.normalize")

    result = await SizeGuard().check(ctx, {"max_characters": 4})
    assert result.action is Action.ALLOW


@pytest.mark.asyncio
async def test_token_limit_counts_full_message_history() -> None:
    ctx = make_ctx("abcd", message_count=3)

    result = await SizeGuard().check(
        ctx,
        {"max_tokens": 5, "encoding_name": "offline-test-encoding"},
    )

    assert result.action is Action.BLOCK
    assert any(reason.startswith("tokens:") for reason in result.reasons)


@pytest.mark.asyncio
async def test_character_limit_checks_each_historical_message() -> None:
    ctx = make_ctx("短", message_count=2)
    ctx.messages[0]["content"] = "一二三四五六"

    result = await SizeGuard().check(ctx, {"max_characters": 5})

    assert result.action is Action.BLOCK
    assert "characters:6>5" in result.reasons
