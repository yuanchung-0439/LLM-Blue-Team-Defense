"""以 Canary 與字元 5-gram Jaccard 偵測系統提示洩漏。"""

from __future__ import annotations

import unicodedata
from typing import Any

from pydantic import Field

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext

__all__ = ["LeakConfig", "LeakGuard", "char_ngram_jaccard"]


class LeakConfig(GuardConfig):
    """系統提示相似度門檻。"""

    threshold: float = Field(default=0.35, gt=0, le=1)
    action: Action | None = Action.BLOCK


class LeakGuard(BaseGuard):
    name = "output.leak"
    stage = Stage.OUTPUT
    ConfigModel = LeakConfig

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = self.parse_config(cfg)
        assert isinstance(config, LeakConfig)
        output = ctx.llm_output
        if not output:
            return self.result(Action.ALLOW)
        if ctx.canary_token and ctx.canary_token in output:
            start = output.index(ctx.canary_token)
            return self.result(
                config.action or Action.BLOCK,
                score=1.0,
                reasons=["canary_leak"],
                findings=[
                    {
                        "type": "canary_leak",
                        "start": start,
                        "end": start + len(ctx.canary_token),
                    }
                ],
            )
        if not ctx.protected_prompt:
            return self.result(Action.ALLOW)
        score = char_ngram_jaccard(ctx.protected_prompt, output)
        if score <= config.threshold:
            return self.result(Action.ALLOW, score=score)
        return self.result(
            config.action or Action.BLOCK,
            score=score,
            reasons=["system_prompt_similarity"],
            findings=[{"type": "system_prompt_similarity", "score": score}],
        )


def char_ngram_jaccard(left: str, right: str, n: int = 5) -> float:
    """計算經 NFKC、大小寫與空白正規化後的字元 n-gram Jaccard。"""
    if n <= 0:
        raise ValueError("n 必須大於 0")
    left_grams = _ngrams(left, n)
    right_grams = _ngrams(right, n)
    union = left_grams | right_grams
    return len(left_grams & right_grams) / len(union) if union else 0.0


def _ngrams(text: str, n: int) -> set[str]:
    normalized = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return {normalized[index : index + n] for index in range(len(normalized) - n + 1)}
