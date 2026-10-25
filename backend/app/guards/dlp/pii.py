"""PII Guard：Presidio analyzer + 台灣 / 診所辨識器 + 中文上下文加分 + 自建遮罩。

- 不使用 presidio-anonymizer（會把 cryptography 卡在含漏洞版本），遮罩以區段替換實作。
- 只建立明確列出的辨識器（台灣格式、診所醫療識別碼、以 `supported_language="zh"` 重建的
  Email / 信用卡 / IP），不載入 Presidio 預設那批以英文為主的辨識器，避免誤判。
- findings 只含實體類型、位置、分數與加鹽雜湊，不含原文（docs/04「不存原始個資」）。
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from typing import Any, Literal

from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
    RecognizerResult,
)
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import CreditCardRecognizer, IpRecognizer
from pydantic import Field

from app.core.config import settings
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.guards.dlp.context_boost import boost_score
from app.guards.dlp.recognizers.tw import create_tw_recognizers
from app.pipeline.context import GuardContext

__all__ = [
    "DEFAULT_ENTITIES",
    "PIIConfig",
    "PIIGuard",
    "build_analyzer",
    "clinic_recognizers",
    "mask_text",
]

MaskStyle = Literal["tag", "mask", "hash"]

DEFAULT_ENTITIES = (
    "TW_ID_NUMBER", "TW_MOBILE", "TW_PHONE", "TW_UBN", "BANK_ACCOUNT", "TW_ADDRESS",
    "TW_MEDICAL_RECORD", "TW_NHI_CARD", "EMAIL_ADDRESS", "CREDIT_CARD", "IP_ADDRESS",
)
"""預設偵測的實體；`PERSON`（中文 NER）效果不穩，需在策略中明確開啟。"""


class PIIConfig(GuardConfig):
    entities: list[str] = Field(default_factory=lambda: list(DEFAULT_ENTITIES))
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    mask_style: MaskStyle = "tag"
    block_entities: list[str] = Field(default_factory=list)
    """出現這些實體時直接 BLOCK（例如高敏感的 CREDIT_CARD），其餘照 `action`（預設 SANITIZE）。"""
    context_window: int = Field(default=10, ge=0, le=50)


def clinic_recognizers() -> list[PatternRecognizer]:
    """診所情境的醫療識別碼；格式為本專題虛構約定，非任何真實醫院的編碼。"""
    return [
        PatternRecognizer(
            supported_entity="TW_MEDICAL_RECORD", supported_language="zh",
            patterns=[Pattern("病歷號 MR+8 碼", r"(?<![A-Za-z0-9])MR\d{8}(?!\d)", 0.6)],
            context=["病歷", "病歷號", "病歷號碼"],
        ),
        PatternRecognizer(
            supported_entity="TW_NHI_CARD", supported_language="zh",
            # 12 碼純數字太常見：基礎分壓低，必須有上下文詞才會超過門檻
            patterns=[Pattern("健保卡號 12 碼", r"(?<!\d)\d{12}(?!\d)", 0.2)],
            context=["健保卡", "健保", "卡號"],
        ),
    ]


def _email_recognizer() -> PatternRecognizer:
    """離線版 Email 辨識器。

    Presidio 內建 `EmailRecognizer` 以 tldextract 驗證網域，第一次使用會連網下載公開後綴清單
    （實測 0.5 s，無網路的容器內會等到逾時），因此改用不連網的 pattern。
    """
    return PatternRecognizer(
        supported_entity="EMAIL_ADDRESS", supported_language="zh",
        patterns=[Pattern("email", r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
                                   r"\.[A-Za-z]{2,}(?![\w-])", 0.8)],
        context=["email", "e-mail", "信箱", "電子郵件", "郵件"],
    )


def _builtin_zh() -> list[EntityRecognizer]:
    # 內建辨識器預設語言為 en；以 supported_language="zh" 重建才會在中文分析時生效
    return [
        _email_recognizer(),
        CreditCardRecognizer(supported_language="zh"),
        IpRecognizer(supported_language="zh"),
    ]


def build_analyzer() -> tuple[AnalyzerEngine, dict[str, list[str]]]:
    """建立中文 AnalyzerEngine；回傳（engine, 實體 → 上下文詞）。"""
    provider = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "zh", "model_name": "zh_core_web_sm"}],
    })
    registry = RecognizerRegistry(supported_languages=["zh"])
    recognizers: list[EntityRecognizer] = [*create_tw_recognizers(), *clinic_recognizers(),
                                           *_builtin_zh()]
    context: dict[str, list[str]] = {}
    for r in recognizers:
        registry.add_recognizer(r)
        for entity in r.supported_entities:
            context.setdefault(entity, []).extend(r.context or [])
    engine = AnalyzerEngine(nlp_engine=provider.create_engine(), registry=registry,
                            supported_languages=["zh"])
    return engine, context


@dataclass(frozen=True)
class _Hit:
    entity: str
    start: int
    end: int
    score: float


def _salted_hash(value: str) -> str:
    return hashlib.sha256((settings.pii_salt + value).encode("utf-8")).hexdigest()[:16]


def _replacement(entity: str, value: str, style: MaskStyle) -> str:
    if style == "mask":  # docs/02：0912345678 → 0912***678（前 4、後 3；過短則整段遮）
        if len(value) < 6:
            return "***"
        front, back = min(4, len(value) // 3 + 1), min(3, len(value) // 4 + 1)
        return value[:front] + "***" + value[-back:]
    if style == "hash":
        return f"<{entity}:{_salted_hash(value)[:8]}>"
    return f"<{entity}>"


def _select(hits: list[_Hit]) -> list[_Hit]:
    """重疊區段保留分數最高（同分取較長）者。"""
    chosen: list[_Hit] = []
    for h in sorted(hits, key=lambda x: (-x.score, -(x.end - x.start), x.start)):
        if all(h.end <= c.start or h.start >= c.end for c in chosen):
            chosen.append(h)
    return sorted(chosen, key=lambda x: x.start)


def mask_text(text: str, hits: list[_Hit], style: MaskStyle = "tag") -> str:
    """由後往前替換，避免位置位移。`hits` 須已去除重疊。"""
    out = text
    for h in sorted(hits, key=lambda x: x.start, reverse=True):
        out = out[:h.start] + _replacement(h.entity, text[h.start:h.end], style) + out[h.end:]
    return out


class PIIGuard(BaseGuard):
    name = "dlp.pii"
    stage = Stage.DLP
    ConfigModel = PIIConfig

    def __init__(self) -> None:
        self._analyzer: AnalyzerEngine | None = None
        self._context: dict[str, list[str]] = {}

    async def load(self) -> None:
        self._analyzer, self._context = await asyncio.to_thread(build_analyzer)

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = self.parse_config(cfg)
        assert isinstance(conf, PIIConfig)
        if self._analyzer is None:
            await self.load()
        text = ctx.current_text
        hits = await asyncio.to_thread(self._analyze, text, conf)
        if not hits:
            return self.result(Action.ALLOW)

        masked = mask_text(text, hits, conf.mask_style)
        entities = sorted({h.entity for h in hits})
        blocked = bool(set(entities) & set(conf.block_entities))
        action = Action.BLOCK if blocked else (conf.action or Action.SANITIZE)
        return self.result(
            action,
            score=round(max(h.score for h in hits), 4),
            reasons=[f"{h.entity}@{h.start}-{h.end}" for h in hits],
            findings=[{"entity": h.entity, "start": h.start, "end": h.end,
                       "score": round(h.score, 4), "hash": _salted_hash(text[h.start:h.end])}
                      for h in hits],
            modified_text=None if blocked else masked,
        )

    def _analyze(self, text: str, conf: PIIConfig) -> list[_Hit]:
        assert self._analyzer is not None
        results: list[RecognizerResult] = self._analyzer.analyze(
            text=text, language="zh", entities=conf.entities, score_threshold=0.0)
        hits = []
        for r in results:
            score = boost_score(r.score, text, r.start, r.end, r.entity_type, self._context,
                                window=conf.context_window)
            if score >= conf.threshold:
                hits.append(_Hit(r.entity_type, r.start, r.end, score))
        return _select(hits)
