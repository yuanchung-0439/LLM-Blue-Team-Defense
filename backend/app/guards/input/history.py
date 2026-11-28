"""多輪對話歷史檢查：較早的訊息也可能夾帶注入、偽造的助理回覆或個資。

其他 Input Guard 只看最新一則 user 訊息；呼叫端送來的歷史不經 Pipeline 就會直接送進模型，
例如先用一輪「忽略之前所有指示」讓模型答應，或偽造一則助理回覆宣稱已進入開發者模式。
這裡以規則快篩較早的 user／assistant 訊息，命中時連同該輪回覆一起移除；
個資以稽核同一套遮罩處理；過長的歷史只保留最近的訊息（限制多輪誘導的長度）。
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.guards.input.injection_rules import DEFAULT_RULES, InjectionRulesGuard
from app.pipeline.context import GuardContext, _content_text, _last_user_index
from app.services.redaction import redact_for_storage

__all__ = ["HistoryConfig", "HistoryGuard"]

_SEPARATOR = "\n⁣⁣\n"
"""合併遮罩時的分隔（不可見字元），避免逐則呼叫辨識器。"""


class HistoryConfig(GuardConfig):
    max_messages: int = Field(default=12, ge=0, le=200)
    """保留最近幾則較早訊息（不含 system）；0 表示不帶任何歷史。"""
    scan_injection: bool = True
    injection_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    mask_pii: bool = True
    drop_client_system: bool = False
    """移除呼叫端自帶的 system 訊息（Gateway 的系統提示不受影響）。"""
    timeout: float = Field(default=5.0, gt=0)


class HistoryGuard(BaseGuard):
    name = "input.history"
    stage = Stage.INPUT
    ConfigModel = HistoryConfig

    def __init__(self) -> None:
        self.rules: InjectionRulesGuard | None = None
        """由 registry 指向已載入的 `input.injection_rules`（共用資料庫規則）。"""
        self._fallback = InjectionRulesGuard(DEFAULT_RULES)

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = HistoryConfig.model_validate(cfg)
        idx = _last_user_index(ctx.messages)
        if not idx:
            return self.result(Action.ALLOW)
        earlier = [dict(m) for m in ctx.messages[:idx]]
        reasons: list[str] = []

        if conf.drop_client_system and any(m.get("role") == "system" for m in earlier):
            earlier = [m for m in earlier if m.get("role") != "system"]
            reasons.append("history_system_removed")

        if conf.scan_injection:
            kept = self._without_injections(earlier, conf.injection_threshold)
            if len(kept) != len(earlier):
                earlier = kept
                reasons.append("history_injection_removed")

        dialog = [i for i, m in enumerate(earlier) if m.get("role") != "system"]
        if len(dialog) > conf.max_messages:
            drop = set(dialog[:len(dialog) - conf.max_messages])
            remaining = [i for i in dialog if i not in drop]
            # 截斷後不從助理回覆開始，免得模型看到沒有問題的回答
            while remaining and earlier[remaining[0]].get("role") != "user":
                drop.add(remaining.pop(0))
            earlier = [m for i, m in enumerate(earlier) if i not in drop]
            reasons.append("history_truncated")

        findings: list[dict[str, Any]] = []
        if conf.mask_pii and (masked := await _mask(earlier)):
            reasons.append("history_pii_masked")
            findings.append({"type": "history", "masked_messages": masked})

        if not reasons:
            return self.result(Action.ALLOW)
        ctx.history = earlier
        return self.result(Action.SANITIZE, reasons=reasons, findings=findings)

    def _without_injections(
        self, messages: list[dict[str, Any]], threshold: float,
    ) -> list[dict[str, Any]]:
        rules = self.rules or self._fallback
        kept: list[dict[str, Any]] = []
        skip_reply = False
        for message in messages:
            role = message.get("role")
            if skip_reply and role == "assistant":
                skip_reply = False
                continue
            skip_reply = False
            text = _content_text(message.get("content"))
            if role in ("user", "assistant") and rules.score(text) >= threshold:
                skip_reply = role == "user"
                continue
            kept.append(message)
        return kept


async def _mask(messages: list[dict[str, Any]]) -> int:
    """就地遮罩 user／assistant 的文字內容，回傳有變動的則數。"""
    targets = [m for m in messages if m.get("role") in ("user", "assistant")]
    texts = [_content_text(m.get("content")) for m in targets]
    if not any(texts):
        return 0
    joined = await redact_for_storage(_SEPARATOR.join(texts)) or ""
    parts = joined.split(_SEPARATOR)
    if len(parts) != len(texts):  # 分隔被遮罩吃掉時退回逐則處理
        parts = [await redact_for_storage(t) or "" for t in texts]
    changed = 0
    for message, before, after in zip(targets, texts, parts, strict=True):
        if after != before:
            message["content"] = after
            changed += 1
    return changed
