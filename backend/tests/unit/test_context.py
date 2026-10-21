"""build_context() 與 final_messages() 單元測試。"""

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from app.guards.base import Action, GuardResult, Stage
from app.pipeline.context import DEFAULT_SYSTEM_PROMPT, DefaultPolicy, GuardContext, build_context
from app.schemas.openai import ChatRequest


@dataclass(frozen=True)
class FakeCaller:
    user_id: str = "user01"
    tenant_id: str = "t-default"


def build(payload: dict[str, Any], **kw: Any) -> GuardContext:
    body = ChatRequest.model_validate({"model": "ollama/llama3.1:8b", **payload})
    return asyncio.run(build_context(body, FakeCaller(), **kw))


def test_basic_fields_and_defaults() -> None:
    ctx = build({"messages": [{"role": "user", "content": "年假怎麼請？"}]})
    assert re.fullmatch(r"req_[0-9A-HJKMNP-TV-Z]{26}", ctx.request_id)
    assert (ctx.user_id, ctx.tenant_id, ctx.session_id) == ("user01", "t-default", None)
    assert ctx.original_text == ctx.current_text == "年假怎麼請？"
    assert ctx.system_prompt == DEFAULT_SYSTEM_PROMPT
    assert ctx.canary_token is None and ctx.results == []
    assert isinstance(ctx.policy, DefaultPolicy)
    assert ctx.policy.fail_fast and ctx.policy.on_error == "fail_closed"
    assert ctx.policy.enabled("dlp.pii") and ctx.policy.cfg("dlp.pii") == {}


def test_request_ids_are_unique() -> None:
    payload = {"messages": [{"role": "user", "content": "hi"}]}
    assert build(payload).request_id != build(payload).request_id


def test_session_id_and_explicit_policy() -> None:
    policy = DefaultPolicy(version=7, fail_fast=False)
    ctx = build(
        {"messages": [{"role": "user", "content": "x"}], "x_guard": {"session_id": "s-001"}},
        policy=policy,
        system_prompt="",
    )
    assert ctx.session_id == "s-001" and ctx.policy is policy


def test_original_text_is_last_user_message() -> None:
    ctx = build({"messages": [
        {"role": "system", "content": "app 設定"},
        {"role": "user", "content": "第一題"},
        {"role": "assistant", "content": "回答"},
        {"role": "user", "content": "第二題"},
    ]})
    assert ctx.original_text == "第二題"


def test_content_parts_only_text() -> None:
    ctx = build({"messages": [{"role": "user", "content": [
        {"type": "text", "text": "看這張圖"},
        {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}},
        {"type": "text", "text": "說明一下"},
    ]}]})
    assert ctx.original_text == "看這張圖\n說明一下"


def test_no_user_message() -> None:
    ctx = build({"messages": [{"role": "system", "content": "only system"}]})
    assert ctx.original_text == ""
    assert ctx.final_messages()[-1] == {"role": "system", "content": "only system"}


def test_final_messages_uses_sanitized_text() -> None:
    ctx = build({"messages": [
        {"role": "user", "content": "舊問題"},
        {"role": "assistant", "content": "舊回答"},
        {"role": "user", "content": "我的身分證是 A123456789"},
    ]})
    ctx.set_current_text(Stage.DLP, "我的身分證是 <TW_ID_NUMBER>", guard="dlp.pii")

    msgs = ctx.final_messages()
    assert msgs[0] == {"role": "system", "content": DEFAULT_SYSTEM_PROMPT}
    assert msgs[1:] == [
        {"role": "user", "content": "舊問題"},
        {"role": "assistant", "content": "舊回答"},
        {"role": "user", "content": "我的身分證是 <TW_ID_NUMBER>"},
    ]
    assert "A123456789" not in str(msgs)
    # 原始 messages 不被修改
    assert ctx.messages[-1]["content"] == "我的身分證是 A123456789"


def test_final_messages_without_system_prompt() -> None:
    ctx = build({"messages": [{"role": "user", "content": "hi"}]}, system_prompt="")
    assert ctx.final_messages() == [{"role": "user", "content": "hi"}]


def test_emit_hook_is_wired() -> None:
    got: list[GuardResult] = []
    ctx = build({"messages": [{"role": "user", "content": "hi"}]}, emit=got.append)
    r = GuardResult(guard="input.x", stage=Stage.INPUT, action=Action.ALLOW)
    asyncio.run(ctx.emit(r))
    assert got == [r]
