"""稽核文字寫入前的個資與憑證遮罩。"""

from __future__ import annotations

import asyncio
import logging
import re
from functools import lru_cache

from presidio_analyzer import PatternRecognizer, RecognizerResult
from spacy.util import is_package

from app.core.config import settings
from app.guards.dlp.context_boost import boost_score
from app.guards.dlp.pii import (
    PIIConfig,
    _builtin_zh,
    _Hit,
    clinic_recognizers,
    get_shared_analyzer,
    is_person_span,
    mask_text,
)
from app.guards.dlp.recognizers.tw import create_tw_recognizers
from app.guards.dlp.secrets import _scan

logger = logging.getLogger(__name__)
_PII_CONFIG = PIIConfig()
_MASKED = re.compile(r"<[A-Z][A-Z_0-9]*(?::[0-9a-f]{8})?>|[\u3400-\u9fff]0(?!\d)[\u3400-\u9fff]?")
_MASK_BOUNDARY = "\ufffd"


async def redact_for_storage(text: str | None) -> str | None:
    """遮罩稽核文字，保留空值及既有遮罩。"""
    if not text:
        return text
    return await asyncio.to_thread(_redact, text)


def _redact(text: str) -> str:
    # 保留字元位置，避免人名或標籤被模型再次辨識。
    analysis_text = _MASKED.sub(lambda match: _MASK_BOUNDARY * len(match[0]), text)
    results, context = _analyze(analysis_text)
    hits = []
    for result in results:
        if _MASK_BOUNDARY in analysis_text[result.start:result.end]:
            continue
        entity = result.entity_type
        if entity == "PERSON" and not is_person_span(text, result.start, result.end):
            continue
        score = boost_score(
            result.score, analysis_text, result.start, result.end, entity, context
        )
        threshold = _PII_CONFIG.person_min_score if entity == "PERSON" else _PII_CONFIG.threshold
        if score >= threshold:
            hits.append(_Hit(entity, result.start, result.end, score))

    # 在原文找憑證，避免個資標籤切斷憑證格式。
    hits.extend(_Hit("SECRET", match.start, match.end, 1.0) for match in _scan(text))
    return mask_text(text, _merge_overlaps(hits))


def _analyze(text: str) -> tuple[list[RecognizerResult], dict[str, list[str]]]:
    # 只載入已安裝的模型，避免觸發 Presidio 自動下載。
    if settings.guard_models_enabled and is_package("zh_core_web_sm"):
        try:
            analyzer, context = get_shared_analyzer()
            results = analyzer.analyze(
                text=text,
                language="zh",
                entities=analyzer.get_supported_entities(language="zh"),
                score_threshold=0.0,
            )
            return results, context
        except Exception:
            logger.warning("稽核個資分析失敗，改用正規表示式辨識器")

    results = []
    context = {}
    for recognizer in _regex_recognizers():
        results.extend(recognizer.analyze(text, recognizer.supported_entities))
        for entity in recognizer.supported_entities:
            context[entity] = recognizer.context or []
    return results, context


@lru_cache(maxsize=1)
def _regex_recognizers() -> tuple[PatternRecognizer, ...]:
    return tuple(
        recognizer
        for recognizer in (*create_tw_recognizers(), *clinic_recognizers(), *_builtin_zh())
        if isinstance(recognizer, PatternRecognizer)
    )


def _merge_overlaps(hits: list[_Hit]) -> list[_Hit]:
    """遮罩重疊命中的完整區間，憑證優先使用憑證標籤。"""
    merged: list[_Hit] = []
    for hit in sorted(hits, key=lambda item: (item.start, -(item.end - item.start))):
        if not merged or hit.start >= merged[-1].end:
            merged.append(hit)
            continue
        previous = merged.pop()
        best = max(
            (previous, hit),
            key=lambda item: (item.entity == "SECRET", item.entity != "PERSON", item.score),
        )
        merged.append(_Hit(best.entity, previous.start, max(previous.end, hit.end), best.score))
    return merged
