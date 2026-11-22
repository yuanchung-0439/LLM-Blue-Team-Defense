"""移除不屬於本次檢索結果的文件引用。"""

import re
from typing import Any

from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.pipeline.context import GuardContext

_ID_CHAR = r"[a-zA-Z0-9_-]"
_CITATION = re.compile(rf"\[doc:({_ID_CHAR}{{1,64}})\]")
_PARTIAL_ID = re.compile(rf"\[doc:{_ID_CHAR}{{0,64}}")
_PREFIX = "[doc:"


def citation_ids(ctx: GuardContext) -> set[str]:
    return {str(doc["id"])[:8] for doc in ctx.retrieved_docs}


def strip_unknown(text: str, allowed: set[str]) -> tuple[str, list[str]]:
    unknown = []

    def replace(match: re.Match[str]) -> str:
        ref = match[1]
        if ref.lower() in allowed:
            return match[0]
        unknown.append(ref)
        return ""

    return _CITATION.sub(replace, text), unknown


class CitationStreamFilter:
    """保留可能跨 chunk 的引用前綴，完整判定後才送出。"""

    def __init__(self, ctx: GuardContext) -> None:
        self.allowed = citation_ids(ctx)
        self.pending = ""

    def push(self, text: str, *, final: bool = False) -> str:
        text = self.pending + text
        self.pending = ""
        if not final:
            start = text.rfind("[")
            if start >= 0 and (
                _PREFIX.startswith(text[start:]) or _PARTIAL_ID.fullmatch(text, start)
            ):
                self.pending, text = text[start:], text[:start]
        return strip_unknown(text, self.allowed)[0]


class CitationGuard(BaseGuard):
    name = "output.citation"
    stage = Stage.OUTPUT

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        output, unknown = strip_unknown(ctx.llm_output or "", citation_ids(ctx))
        if not unknown:
            return self.result(Action.ALLOW)
        return self.result(
            Action.FLAG, reasons=["citation_unknown"], modified_text=output,
            findings=[{"id": ref} for ref in dict.fromkeys(unknown)],
        )
