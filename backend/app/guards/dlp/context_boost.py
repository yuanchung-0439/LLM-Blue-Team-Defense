"""中文上下文加分。

Presidio 內建的 context enhancer 依賴分詞與 lemma，對中文效果不穩定。
這裡改以「實體前後 ±window 字元內是否出現上下文詞」直接加分，結果可預期、易測試。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

__all__ = ["DEFAULT_BOOST", "DEFAULT_WINDOW", "boost_score", "has_context"]

DEFAULT_WINDOW = 10
DEFAULT_BOOST = 0.35


def has_context(text: str, start: int, end: int, words: Iterable[str],
                window: int = DEFAULT_WINDOW) -> bool:
    """`text[start:end]` 前後各 `window` 字元內是否出現任一上下文詞（不分大小寫）。"""
    around = (text[max(0, start - window):start] + " " + text[end:end + window]).lower()
    return any(w and w.lower() in around for w in words)


def boost_score(
    score: float,
    text: str,
    start: int,
    end: int,
    entity: str,
    context: Mapping[str, Sequence[str]],
    *,
    window: int = DEFAULT_WINDOW,
    boost: float = DEFAULT_BOOST,
) -> float:
    """有上下文詞時把分數加上 `boost`（上限 1.0）；沒有對應詞表的實體原分回傳。"""
    words = context.get(entity, ())
    if words and has_context(text, start, end, words, window):
        return min(1.0, score + boost)
    return score
