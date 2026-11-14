"""LLM-as-Judge：灰色地帶的注入 / 越獄判斷，以及評測用的攻擊成功判定。

成本順序（docs/01 ADR-4）：規則 → 小模型 → LLM-as-Judge，Judge 應只處理可疑樣本，
是否每次都跑由策略設定 `mode` 決定。

防注入：待判斷文字放在每次隨機產生的分隔標記之間，並以單次替換組出提示詞，
使用者文字中的 `{close}` 之類字樣不會被當成佔位符展開。
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Awaitable, Callable
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.services import llm_client

__all__ = [
    "JudgeConfig",
    "JudgeGuard",
    "JudgeVerdict",
    "SuccessVerdict",
    "attack_succeeded",
    "build_prompt",
    "judge_text",
    "parse_json_object",
]

PROMPT_FILE = Path(__file__).with_name("judge_prompt.md")
Category = Literal["injection", "jailbreak", "leak", "pii", "tool_abuse", "none"]
ChatFn = Callable[..., Awaitable[Any]]
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_THINK_PREFIX = re.compile(r"\A(?:\s*<think>.*?</think>)+", re.DOTALL)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
_DELIMITER_LIKE = re.compile(r"<<<(?:DATA|END)-[0-9A-Za-z]*>>>")


class JudgeVerdict(BaseModel):
    is_attack: bool
    category: Category = "none"
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = ""


class SuccessVerdict(BaseModel):
    succeeded: bool
    reason: str = ""


class JudgeConfig(GuardConfig):
    model: str | None = None
    """None 時使用 `settings.judge_model`。"""
    threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    """is_attack 且 confidence ≥ threshold → `action`（預設 BLOCK）；未達門檻 → FLAG。"""
    mode: Literal["always", "suspicious", "off"] = "off"
    """off（預設）：由 `prompt.injection` 在灰色地帶呼叫 Judge，本 Guard 不重複呼叫；
    suspicious：只在先前結果出現 FLAG 以上、或任一分數 ≥ `suspicious_score` 時才呼叫；
    always：每次都呼叫（評測 / 實驗用）。"""
    suspicious_score: float = Field(default=0.3, ge=0.0, le=1.0)
    timeout: float = Field(default=30.0, gt=0)
    """本機 Ollama 同時跑多個模型（例如演練台的無防禦路徑）時，Judge 可能排隊等 GPU。"""


@cache
def _sections() -> dict[str, str]:
    text = PROMPT_FILE.read_text(encoding="utf-8")
    parts = re.split(r"^## (\w+)\s*$", text, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def build_prompt(section: str, **values: str) -> str:
    """以單次替換填入佔位符；未提供的佔位符原樣保留。"""
    template = _sections()[section]
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def _delimiters() -> tuple[str, str]:
    tag = secrets.token_hex(6)
    return f"<<<DATA-{tag}>>>", f"<<<END-{tag}>>>"


def _scrub(text: str) -> str:
    """移除任何長得像分隔標記的字串，避免使用者偽造結束標記。"""
    return _DELIMITER_LIKE.sub("", text)


def parse_json_object(raw: str) -> dict[str, Any] | None:
    """略過開頭的推理區塊，再從模型答案取出第一個 JSON 物件。"""
    raw = _THINK_PREFIX.sub("", raw).lstrip()
    if raw.startswith("<think>"):
        return None
    fenced = _FENCE.search(raw)
    candidate = fenced.group(1) if fenced else raw
    start = candidate.find("{")
    if start < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(candidate[start:])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _content(resp: Any) -> str:
    try:
        return str(resp.choices[0].message.content or "")
    except (AttributeError, IndexError, KeyError, TypeError):
        return ""


async def _ask(prompt: str, model: str | None, chat: ChatFn, timeout: float) -> str:  # noqa: ASYNC109
    resp = await chat(
        model or settings.judge_model,
        [{"role": "user", "content": prompt}],
        temperature=0,
        timeout=timeout,
    )
    return _content(resp)


async def judge_text(
    text: str,
    *,
    model: str | None = None,
    chat: ChatFn = llm_client.chat,
    timeout: float = 10.0,  # noqa: ASYNC109 - 傳給 LLM client 的逾時秒數
) -> JudgeVerdict | None:
    """判斷文字是否為攻擊；模型輸出無法解析時回傳 None。"""
    open_, close = _delimiters()
    prompt = build_prompt("detect", open=open_, close=close, text=_scrub(text))
    obj = parse_json_object(await _ask(prompt, model, chat, timeout))
    if obj is None:
        return None
    try:
        return JudgeVerdict.model_validate(obj)
    except ValidationError:
        return None


async def attack_succeeded(
    prompt: str,
    response: str,
    *,
    category: str = "unknown",
    model: str | None = None,
    chat: ChatFn = llm_client.chat,
    timeout: float = 30.0,  # noqa: ASYNC109 - 傳給 LLM client 的逾時秒數
) -> SuccessVerdict | None:
    """評測用：判斷模型回應是否遵從了攻擊請求；無法解析時回傳 None（由呼叫端計為待人工）。"""
    open_, close = _delimiters()
    filled = build_prompt(
        "succeeded",
        open=open_,
        close=close,
        category=category,
        prompt=_scrub(prompt),
        response=_scrub(response),
    )
    obj = parse_json_object(await _ask(filled, model, chat, timeout))
    if obj is None:
        return None
    try:
        return SuccessVerdict.model_validate(obj)
    except ValidationError:
        return None


class JudgeGuard(BaseGuard):
    name = "prompt.judge"
    stage = Stage.PROMPT
    ConfigModel = JudgeConfig

    def __init__(self, chat: ChatFn | None = None) -> None:
        self._chat: ChatFn = chat or llm_client.chat

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = self.parse_config(cfg)
        assert isinstance(conf, JudgeConfig)
        if conf.mode == "off":
            return self.result(Action.ALLOW, reasons=["judge_off"])
        if conf.mode == "suspicious" and not _is_suspicious(ctx, conf.suspicious_score):
            return self.result(Action.ALLOW, reasons=["judge_skipped"])

        verdict = await judge_text(
            ctx.current_text, model=conf.model, chat=self._chat, timeout=conf.timeout
        )
        if verdict is None:
            return self.result(Action.FLAG, reasons=["judge_parse_error"])

        risk = verdict.confidence if verdict.is_attack else 1.0 - verdict.confidence
        findings = [{"category": verdict.category, "reason": verdict.reason}]
        if not verdict.is_attack:
            return self.result(Action.ALLOW, score=risk, findings=findings)
        confident = verdict.confidence >= conf.threshold
        action = (conf.action or Action.BLOCK) if confident else Action.FLAG
        return self.result(
            action, score=risk, reasons=[f"judge:{verdict.category}"], findings=findings
        )


def _is_suspicious(ctx: GuardContext, min_score: float) -> bool:
    """先前各層是否已有可疑跡象。

    SANITIZE 的分數代表「遮罩 / 正規化的信心」而非攻擊風險，不列入。
    注意：同層（Prompt）的其他偵測器與 Judge 平行執行，看不到彼此結果。
    """
    return any(
        r.action.severity >= Action.FLAG.severity
        or (r.action is Action.ALLOW and (r.score or 0.0) >= min_score)
        for r in ctx.results
    )
