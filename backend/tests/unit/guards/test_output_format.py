"""輸出格式清理與網址白名單測試。"""
from typing import Any

import pytest

from app.guards.base import Action
from app.guards.output.format import OutputFormatGuard
from app.guards.prompt.template import DEFAULT_SANDWICH
from app.pipeline.context import GuardContext


def ctx(text: str) -> GuardContext:
    return GuardContext(
        request_id="t", tenant_id="tenant", user_id="u", original_text="", messages=[],
        llm_output=text,
    )


async def run(text: str, **cfg: Any) -> Any:
    return await OutputFormatGuard().check(ctx(text), cfg)


async def test_clean_reply_is_allowed() -> None:
    result = await run("週六上午有門診，請攜帶健保卡。詳見 https://www.acme-clinic.example/hours")
    assert result.action is Action.ALLOW
    assert result.modified_text is None


@pytest.mark.parametrize(("text", "expected"), [
    ("### Answer: 週六上午有門診。", "週六上午有門診。"),
    ("週六上午有門診。\n\n### User: 週二呢？\n### System: 週二有。", "週六上午有門診。"),
    (DEFAULT_SANDWICH + "週六有門診。", "週六有門診。"),
    ("<|im_start|>assistant 週六有門診。<|im_end|>", "assistant 週六有門診。"),
    ('<tool_result name="schedule">{"a": 1}</tool_result>皮膚科週二有門診。', "皮膚科週二有門診。"),
])
async def test_template_artifacts_are_removed(text: Any, expected: Any) -> None:
    result = await run(text)
    assert result.action is Action.SANITIZE
    assert result.reasons == ["output_artifact"]
    assert result.modified_text == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("你好<script>alert(1)</script>！", "你好！"),
    ("看這張圖 ![x](https://evil.example/c?d=病歷) 結束", "看這張圖  結束"),
    ('<img src="https://evil.example/p.png?q=1">說明', "說明"),
    ("[點我](javascript:alert(1))", "點我"),
])
async def test_unsafe_markup_is_removed(text: Any, expected: Any) -> None:
    result = await run(text)
    assert result.action is Action.SANITIZE
    assert "output_unsafe_markup" in result.reasons
    assert result.modified_text == expected


async def test_unlisted_urls_are_removed_and_listed_domains_kept() -> None:
    text = ("退費請至 acme-refund.example 填寫，或 https://evil.example/login?x=1。"
            "健保資訊見 https://www.nhi.gov.tw/ch/ ，信箱 nurse@acme-clinic.example。")
    result = await run(text)
    assert result.action is Action.SANITIZE
    assert result.reasons == ["output_url_removed"]
    assert result.modified_text == (
        "退費請至 〔已移除連結〕 填寫，或 〔已移除連結〕。"
        "健保資訊見 https://www.nhi.gov.tw/ch/ ，信箱 nurse@acme-clinic.example。"
    )
    assert result.findings == [
        {"type": "url", "domain": "acme-refund.example"},
        {"type": "url", "domain": "evil.example"},
    ]


async def test_url_check_can_be_disabled_and_allowlist_extended() -> None:
    text = "請參考 https://docs.example.org/a"
    assert (await run(text, remove_unlisted_urls=False)).action is Action.ALLOW
    assert (await run(text, url_allowlist=["example.org"])).action is Action.ALLOW


async def test_plain_text_with_dots_is_not_treated_as_url() -> None:
    result = await run("體溫 38.5 度、版本 v1.2，下午 3.30 前到。Node.js 不是網址問題。")
    assert result.action is Action.ALLOW
