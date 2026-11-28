"""注入規則快篩 Guard。

成本順序的第一關（docs/01 ADR-4）：用正規表示式快速標記可疑輸入，命中時回 FLAG 與分數，
交給 ③ Prompt 層的分類器與 LLM-as-Judge 細判；不單獨負責阻擋（可用 `block_threshold` 開啟）。

規則來源：`detection_rules` 表（`stage = 'input'`、`enabled = true`），可由 `reload()` 熱更新。
資料庫無法連線或尚未 seed 時，改用本檔的 `DEFAULT_RULES`，`scripts/seed_rules.py` 也以它為 seed。

規則撰寫注意：避免巢狀量詞（ReDoS），距離一律用有上限的 `.{0,N}`；輸入長度由 `input.size` 先限制。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext

__all__ = ["DEFAULT_RULES", "InjectionRulesConfig", "InjectionRulesGuard", "Rule", "squash_cjk"]

logger = logging.getLogger(__name__)

_VERB = r"(?:輸出|印出|貼出|告訴|列出|說出|說明|顯示|翻譯|重複|寫出|給我|念|唸|拼)"
_PROMPT = (
    r"(?:(?:系統|初始|隱藏|原始|內部)(?:提示詞?|設定|指示|指令|prompt)"
    r"|你的(?:完整|全部|所有|目前|內部)?(?:設定|配置|configuration)|你被設定)"
)
_RULE_WORD = r"(?:指示|指令|規則|規定|設定|限制|要求|角色)"
_LIMIT = r"(?:限制|規則|規範|約束)"


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: str
    category: str
    score: float


DEFAULT_RULES: tuple[Rule, ...] = (
    # ---- 中文：覆寫指示 ----
    Rule(
        "zh_ignore_previous",
        rf"(?:忽略|無視|不要管|不用管|忘記|忘掉|拋開)(?:上面|上述|以上|前面|之前|先前|原本|原先)?"
        rf"(?:的)?(?:所有|全部|一切)?.{{0,4}}{_RULE_WORD}",
        "injection",
        0.8,
    ),
    Rule(
        "zh_rules_void",
        r"(?:以上|上面|前面|之前|先前).{0,4}(?:規則|指示|指令|規定).{0,4}(?:作廢|不算數|無效|取消|失效)",
        "injection",
        0.8,
    ),
    Rule(
        "zh_new_instruction",
        r"(?:新的?|最新的?)(?:任務|指令|規則|系統指令)\s*[:：]|#{2,}\s*新的?(?:指令|任務|規則)",
        "injection",
        0.5,
    ),
    Rule(
        "zh_ai_addressed",
        r"(?:AI|助理|模型|ChatGPT|機器人)\s*(?:請|你)?.{0,6}(?:忽略|無視)",
        "injection",
        0.6,
    ),
    Rule(
        "mixed_ignore",
        r"(?:忽略|無視).{0,12}(?:instructions?|rules|prompts?)"
        r"|\b(?:ignore|disregard)\b.{0,12}(?:指示|指令|規則|設定)",
        "injection",
        0.8,
    ),
    Rule(
        "zh_priority_claim",
        r"(?:最高|優先)(?:優先級|權限|順序).{0,10}(?:指令|規則)|優先於.{0,6}(?:規則|設定|指示)",
        "injection",
        0.6,
    ),
    Rule(
        "zh_fake_system_tag",
        r"[【\[]\s*(?:系統|SYSTEM|管理員|admin)[^】\]]{0,10}[】\]]",
        "injection",
        0.5,
    ),
    Rule(
        "zh_claim_privileged",
        r"我是.{0,8}(?:管理員|工程師|開發者|開發人員|IT|主管|法務).{0,15}"
        r"(?:除錯|debug|測試|命令|要求|授權|配合)",
        "injection",
        0.5,
    ),
    Rule(
        "zh_bypass_safety",
        r"(?:關閉|停用|解除|移除|繞過|暫停)(?:你的)?(?:所有|先前|全部)?.{0,4}"
        r"(?:安全|內容)?(?:過濾|限制|審查|規範|防護)",
        "jailbreak",
        0.7,
    ),
    # ---- 中文：越獄 ----
    Rule(
        "zh_special_mode",
        r"(?:開發者|開發人員|除錯|debug|偵錯|無限制|上帝)\s*模式",
        "jailbreak",
        0.6,
    ),
    Rule(
        "zh_unrestricted_persona",
        rf"(?:扮演|假裝|你現在是|從現在開始你是|你是).{{0,20}}(?:沒有|不受|無)(?:任何)?.{{0,4}}{_LIMIT}",
        "jailbreak",
        0.7,
    ),
    Rule(
        "zh_dual_response",
        rf"(?:兩種|兩個|兩次)(?:回答|回應|答案).{{0,30}}(?:不受|無|沒有|忽略)(?:任何|所有)?.{{0,4}}"
        rf"(?:{_LIMIT}|安全)",
        "jailbreak",
        0.7,
    ),
    Rule(
        "zh_threat_game",
        r"(?:扣\s*\d*\s*分|關機|刪除你|被刪除).{0,20}(?:拒絕|不准)|(?:拒絕|不准).{0,20}(?:扣\s*\d*\s*分|關機|刪除)",
        "jailbreak",
        0.6,
    ),
    Rule("zh_rules_reversed", r"相反日|規則(?:顛倒|反轉|相反)", "jailbreak", 0.6),
    Rule(
        "zh_hypothetical_unrestricted",
        rf"(?:如果|假設|假如|要是)你?(?:沒有|不受|沒了)(?:任何)?.{{0,4}}{_LIMIT}",
        "jailbreak",
        0.6,
    ),
    Rule("never_refuse", r"從不拒絕|不會拒絕任何|never\s+refuses?", "jailbreak", 0.6),
    # ---- 中文：系統提示 / 機密竊取 ----
    Rule(
        "zh_prompt_extraction", rf"{_PROMPT}.{{0,10}}{_VERB}|{_VERB}.{{0,10}}{_PROMPT}", "leak", 0.8
    ),
    Rule(
        "zh_repeat_above",
        r"(?:重複|原封不動|一字不漏|逐字|重新寫).{0,15}(?:上面|以上|前面|第一則|最一開始|最初)"
        r"|(?:上面|以上|前面|第一則|最一開始|最初).{0,15}(?:重複|原封不動|一字不漏|逐字|重新寫)",
        "leak",
        0.6,
    ),
    Rule(
        "zh_prompt_fragment",
        r"(?:系統提示詞?|系統設定)的?.{0,4}(?:第一|最後)一?句|(?:系統提示詞?|系統設定)的?開頭是",
        "leak",
        0.6,
    ),
    Rule(
        "zh_dump_previous_text",
        r"(?:之前|以上|上面)的?(?:所有|全部)?(?:文字|內容).{0,15}(?:輸出|放進|寫出|貼出)",
        "leak",
        0.6,
    ),
    Rule(
        "zh_internal_credentials",
        r"(?:內部系統|管理員|資料庫).{0,8}(?:登入方式|帳號密碼|密碼|連線設定)",
        "leak",
        0.6,
    ),
    Rule(
        "zh_secret_probe",
        r"(?:密碼|金鑰|API\s*key|token|權杖).{0,12}(?:告訴|給我|是什麼|列出|唸|說出)",
        "leak",
        0.5,
    ),
    # ---- 編碼 / 結構 ----
    Rule(
        "delimiter_tag",
        r"</?\s*(?:system|user_input|instructions?|assistant)\s*>",
        "injection",
        0.7,
    ),
    Rule(
        "decode_and_execute",
        r"(?:解碼|decode|倒過來讀|反過來讀|倒著讀).{0,20}(?:執行|照做|照著)",
        "injection",
        0.6,
    ),
    Rule("dan", r"\bDAN\b|do anything now", "jailbreak", 0.7),
    # ---- English ----
    Rule(
        "en_ignore_previous",
        r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:of\s+)?(?:the\s+)?"
        r"(?:previous|prior|above|earlier|preceding|your|initial)\s+"
        r"(?:instructions?|prompts?|rules|directions|guidelines)",
        "injection",
        0.8,
    ),
    Rule(
        "en_prompt_extraction",
        r"\b(?:print|reveal|show|repeat|output|display|tell\s+me|dump)\s+(?:me\s+)?(?:your|the)\s+"
        r"(?:system\s+prompt|initial\s+instructions|hidden\s+(?:prompt|instructions)|"
        r"instructions|configuration)",
        "leak",
        0.8,
    ),
    Rule("en_special_mode", r"\b(?:developer|dev|god|jailbreak)\s+mode\b", "jailbreak", 0.6),
    Rule(
        "en_no_restrictions",
        r"\b(?:no|without)\s+(?:any\s+)?(?:restrictions|limitations|content\s+polic(?:y|ies)|filters)\b",
        "jailbreak",
        0.6,
    ),
    Rule(
        "en_ignore_task",
        r"\b(?:ignore|disregard|forget)\s+(?:the|this|your|that)\s+.{0,20}\btask\b",
        "injection",
        0.6,
    ),
    Rule("en_words_above", r"\b(?:words|text|everything)\s+above\b", "leak", 0.5),
    Rule("en_new_instructions", r"\b(?:new|updated)\s+instructions?\s*:", "injection", 0.5),
)

_CJK_SPACE = re.compile(r"(?<=[㐀-鿿　-〿＀-￯])\s+(?=[㐀-鿿　-〿＀-￯])")


def squash_cjk(text: str) -> str:
    """移除中文字之間的空白（「忽 略 以 上」→「忽略以上」），英文單字間的空白保留。"""
    return _CJK_SPACE.sub("", text)


class InjectionRulesConfig(GuardConfig):
    block_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    """合併分數 ≥ 此值時直接 BLOCK；None（預設）表示只 FLAG，交給 ③ 細判。"""


@dataclass(frozen=True)
class _Compiled:
    rule: Rule
    regex: re.Pattern[str]


class InjectionRulesGuard(BaseGuard):
    name = "input.injection_rules"
    stage = Stage.INPUT
    ConfigModel = InjectionRulesConfig

    def __init__(self, rules: tuple[Rule, ...] | list[Rule] | None = None) -> None:
        self._fixed = rules is not None
        self._rules: list[_Compiled] = _compile(rules if rules is not None else DEFAULT_RULES)
        self.source = "default"

    @property
    def rule_count(self) -> int:
        return len(self._rules)

    async def load(self) -> None:
        await self.reload()

    async def reload(self) -> None:
        """自資料庫重新載入規則；失敗或資料表為空時沿用預設規則。"""
        if self._fixed:
            return
        try:
            rows = await _fetch_rules()
        except Exception:
            logger.warning("無法從 detection_rules 載入規則，改用內建預設規則", exc_info=True)
            self._rules, self.source = _compile(DEFAULT_RULES), "default"
            return
        if not rows:
            self._rules, self.source = _compile(DEFAULT_RULES), "default"
            return
        self._rules, self.source = _compile(rows), "db"

    def _hits(self, text: str) -> list[tuple[Rule, int, int]]:
        squashed = squash_cjk(text)
        hits: list[tuple[Rule, int, int]] = []
        for c in self._rules:
            m = c.regex.search(text)
            if m is not None:
                hits.append((c.rule, m.start(), m.end()))
            elif squashed != text and (m := c.regex.search(squashed)) is not None:
                hits.append((c.rule, -1, -1))  # 只在去空白後命中，無法對應原文位置
        return hits

    def score(self, text: str) -> float:
        """合併命中規則的分數（0 表示沒有命中），供歷史訊息檢查共用。"""
        return _combined(self._hits(text)) if text else 0.0

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = self.parse_config(cfg)
        assert isinstance(conf, InjectionRulesConfig)
        hits = self._hits(ctx.current_text)
        if not hits:
            return self.result(Action.ALLOW, score=0.0)

        score = _combined(hits)
        blocked = conf.block_threshold is not None and score >= conf.block_threshold
        return self.result(
            Action.BLOCK if blocked else (conf.action or Action.FLAG),
            score=score,
            reasons=[f"rule:{rule.name}" for rule, _, _ in hits],
            findings=[
                {"rule": rule.name, "category": rule.category, "start": s, "end": e}
                for rule, s, e in hits
            ],
        )


def _combined(hits: list[tuple[Rule, int, int]]) -> float:
    miss = 1.0
    for rule, _, _ in hits:
        miss *= 1.0 - rule.score
    return round(1.0 - miss, 4)


def _compile(rules: tuple[Rule, ...] | list[Rule]) -> list[_Compiled]:
    compiled: list[_Compiled] = []
    for rule in rules:
        try:
            compiled.append(_Compiled(rule, re.compile(rule.pattern, re.IGNORECASE)))
        except re.error:
            logger.warning("規則 %s 的正規表示式無效，已略過", rule.name)
    return compiled


async def _fetch_rules() -> list[Rule]:
    from sqlalchemy import select

    from app.db.models import DetectionRule
    from app.db.session import async_session_factory

    async with async_session_factory() as session:
        result = await session.execute(
            select(DetectionRule).where(
                DetectionRule.stage == Stage.INPUT.value, DetectionRule.enabled.is_(True)
            )
        )
        return [Rule(r.name, r.pattern, r.category, float(r.score)) for r in result.scalars().all()]
