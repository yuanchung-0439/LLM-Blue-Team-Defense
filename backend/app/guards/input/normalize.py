"""輸入正規化 Guard，降低 Unicode 與同形字繞過風險。"""

from __future__ import annotations

import asyncio
import importlib
import re
import unicodedata
from typing import Any, Protocol, cast

from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.guards.input.homoglyphs import replace_homoglyphs
from app.pipeline.context import GuardContext

__all__ = ["NormalizeGuard"]

_HSPACE = re.compile(r"[^\S\n]+")
_BLANK_LINES = re.compile(r"\n{3,}")
# 中文常用的全形標點：NFKC 會轉成半形，但它們不是繞過手法，保留原樣，
# 否則幾乎每句中文都會被判為 SANITIZE。全形英數字仍會轉成半形（繞過常用）。
_KEEP_FULLWIDTH = frozenset(
    "，。、！？：；（）「」『』《》〈〉【】"
    "～％＃＆＊＋－／＜＝＞＠［］＿｛｜｝"
)
_KEEP_SPLIT = re.compile("([" + re.escape("".join(sorted(_KEEP_FULLWIDTH))) + "])")


class _Converter(Protocol):
    def convert(self, text: str) -> str: ...


class _FallbackConverter:
    """OpenCC 未安裝時的有限降級；正式環境仍應安裝 OpenCC。"""

    _phrases = {
        "软件": "軟體",
        "信息": "資訊",
        "里面": "裡面",
    }
    _characters = str.maketrans(
        {
            "个": "個",
            "为": "為",
            "会": "會",
            "发": "發",
            "后": "後",
            "国": "國",
            "学": "學",
            "实": "實",
            "将": "將",
            "应": "應",
            "数": "數",
            "时": "時",
            "术": "術",
            "来": "來",
            "测": "測",
            "统": "統",
            "网": "網",
            "这": "這",
            "过": "過",
            "里": "裡",
            "关": "關",
            "验": "驗",
        }
    )

    def convert(self, text: str) -> str:
        for source, target in self._phrases.items():
            text = text.replace(source, target)
        return text.translate(self._characters)


def _build_converter() -> _Converter:
    try:
        module = importlib.import_module("opencc")
    except ImportError:
        return _FallbackConverter()
    converter_class = module.OpenCC
    return cast(_Converter, converter_class("s2twp"))


class NormalizeGuard(BaseGuard):
    """依固定順序正規化文字，但不直接修改 `GuardContext`。"""

    name = "input.normalize"
    stage = Stage.INPUT

    def __init__(self) -> None:
        self._converter: _Converter | None = None

    async def load(self) -> None:
        self._converter = await asyncio.to_thread(_build_converter)

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        self.parse_config(cfg)
        if self._converter is None:
            await self.load()
        assert self._converter is not None

        normalized = _nfkc_keep_cjk_punct(ctx.current_text)
        normalized, removed_count = _remove_invisible(normalized)
        if _has_simplified_only(normalized):
            normalized = await asyncio.to_thread(self._converter.convert, normalized)
        normalized = replace_homoglyphs(normalized)
        normalized = _HSPACE.sub(" ", normalized)
        normalized = _BLANK_LINES.sub("\n\n", normalized).strip()

        if normalized == ctx.current_text:
            return self.result(Action.ALLOW)

        reasons = ["normalized"]
        findings: list[dict[str, Any]] = []
        if removed_count:
            reasons.append(f"removed_invisible:{removed_count}")
            findings.append({"type": "removed_invisible", "count": removed_count})
        return self.result(
            Action.SANITIZE,
            reasons=reasons,
            findings=findings,
            modified_text=normalized,
        )


def _has_simplified_only(text: str) -> bool:
    """是否含有「純簡體字」：中日韓統一表意文字中，無法以 Big5（cp950）編碼者。

    s2twp 套用在繁體文字上會誤改（台→臺、系→係、文件→檔案），所以只有偵測到
    純簡體字時才轉換。繁中常用字都在 Big5 內；统、词、输等純簡體字則不在。
    """
    for ch in text:
        if "一" <= ch <= "鿿":
            try:
                ch.encode("cp950")
            except UnicodeEncodeError:
                return True
    return False


def _nfkc_keep_cjk_punct(text: str) -> str:
    """NFKC 正規化，但保留 `_KEEP_FULLWIDTH` 中的中文全形標點。"""
    parts = _KEEP_SPLIT.split(text)
    return "".join(
        part if part in _KEEP_FULLWIDTH else unicodedata.normalize("NFKC", part) for part in parts
    )


def _remove_invisible(text: str) -> tuple[str, int]:
    kept: list[str] = []
    removed = 0
    for character in text:
        codepoint = ord(character)
        if (
            0x200B <= codepoint <= 0x200F
            or codepoint in {0x2060, 0xFEFF}
            or 0xE0000 <= codepoint <= 0xE007F
        ):
            removed += 1
        else:
            kept.append(character)
    return "".join(kept), removed
