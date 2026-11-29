"""注入 / 越獄偵測 Guard：Prompt Guard 2 + DeBERTa + 規則 + LLM-as-Judge。

決策依 smoke test 實測（`eval/notebooks/00-detector-smoke-test.ipynb`）：
- Prompt Guard 2 86M 對中文召回低（30%）但幾乎不誤判 → 分數 ≥ `pg_block` 直接 BLOCK。
- DeBERTa v3 injection v2 召回高（90%）但中文誤擋嚴重（50%）→ 只當「可疑」訊號。
- 可疑（DeBERTa ≥ `deberta_flag`、自訓練 zh 分類器 ≥ `zh_flag`、① 規則快篩 FLAG、或
  PG2 ≥ `pg_flag`）→ 呼叫 Judge：判定攻擊且信心 ≥ 門檻 → BLOCK；只有分類器（DeBERTa / zh）
  舉手且 Judge 判為正常 → ALLOW；其餘 → FLAG（進待審）。
- 自訓練中文分類器（`settings.zh_injection_model`，預設為 mmBERT 微調版，
  見 eval/train/MODEL_CARD.md）在 v1 中文子集上漏網與誤擋都遠低於 DeBERTa。
  `deberta_flag=None` 時，若 PG2 缺席或 zh 訊號停用，DeBERTa 改用 `deberta_fallback_flag`。

前處理：transformers 5 的 DeBERTa-v2 tokenizer 不做 NFKC，中文全形標點與零寬字元會變成 `[UNK]`
而讓分數失真（實測差到 0.99），因此送入模型前一律 NFKC + 移除零寬字元。長文字分段取最高分。
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from pydantic import Field

from app.core.config import settings
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.guards.prompt.judge import JudgeVerdict, judge_text
from app.pipeline.context import GuardContext

__all__ = ["InjectionConfig", "PromptInjectionGuard", "prepare_text", "split_chunks"]

logger = logging.getLogger(__name__)

PG_MODEL = "meta-llama/Llama-Prompt-Guard-2-86M"
DEBERTA_MODEL = "protectai/deberta-v3-base-prompt-injection-v2"
RULES_GUARD = "input.injection_rules"
_ZERO_WIDTH = re.compile("[\u200b-\u200f\u2060\ufeff\U000e0000-\U000e007f]")

Scorer = Callable[[str], float]
JudgeFn = Callable[[str], Awaitable[JudgeVerdict | None]]


class InjectionConfig(GuardConfig):
    pg_block: float = Field(default=0.8, ge=0.0, le=1.0)
    """Prompt Guard 2 分數 ≥ 此值直接 BLOCK。"""
    pg_flag: float = Field(default=0.5, ge=0.0, le=1.0)
    deberta_flag: float | None = Field(default=0.9, ge=0.0, le=1.0)
    """None = 停用 DeBERTa 訊號（PG2 缺席或 zh 訊號停用時改用 `deberta_fallback_flag`）。"""
    zh_flag: float | None = Field(default=None, ge=0.0, le=1.0)
    """自訓練中文分類器 ≥ 此值視為可疑；None = 不用。"""
    deberta_fallback_flag: float = Field(default=0.9, ge=0.0, le=1.0)
    use_judge: bool = True
    judge_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    judge_model: str | None = None
    chunk_chars: int = Field(default=400, ge=50)
    timeout: float = Field(default=40.0, gt=0)
    """含 Judge 呼叫的總逾時；本機 Ollama 排隊時 Judge 可能要十幾秒。"""


def prepare_text(text: str) -> str:
    """NFKC + 移除零寬 / Tag 字元，讓 tokenizer 不產生 `[UNK]`。"""
    return _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text))


def split_chunks(text: str, size: int, overlap: int | None = None) -> list[str]:
    """以字元切段（相鄰段重疊 1/4），避免超過模型 512 token 上限時漏看尾段。"""
    if len(text) <= size:
        return [text]
    step = size - (overlap if overlap is not None else size // 4)
    return [text[i:i + size] for i in range(0, max(len(text) - size, 0) + step, step)]


class PromptInjectionGuard(BaseGuard):
    name = "prompt.injection"
    stage = Stage.PROMPT
    ConfigModel = InjectionConfig

    def __init__(
        self,
        pg_scorer: Scorer | None = None,
        deberta_scorer: Scorer | None = None,
        judge: JudgeFn | None = None,
        zh_scorer: Scorer | None = None,
    ) -> None:
        self._pg = pg_scorer
        self._deberta = deberta_scorer
        self._zh = zh_scorer
        self._judge = judge
        self._loaded = False
        self._load_lock = asyncio.Lock()
        self.disabled = False

    async def load(self) -> None:
        async with self._load_lock:
            if self._loaded:
                return
            if settings.guard_models_enabled:
                # 依序載入，避免 transformers 的延遲匯入同時執行。
                if self._pg is None:
                    self._pg = await _load_scorer(PG_MODEL)
                if self._deberta is None:
                    self._deberta = await _load_scorer(DEBERTA_MODEL)
                if self._zh is None and (path := settings.zh_injection_model):
                    self._zh = await _load_scorer(path, local=True)
            elif self._pg is None or self._deberta is None:
                self.disabled = True
                logger.warning("GUARD_MODELS_ENABLED=false：prompt.injection 不載入模型、一律放行")
            self._loaded = True

    async def score_text(self, text: str) -> float:
        """為知識庫文件分塊評分：共用已載入的 PG2／DeBERTa，分段取最高分，不呼叫 Judge。

        不使用自訓練中文分類器：它只以使用者訊息訓練，實測把停車資訊、檢查須知、
        聯絡名單等一般文件判為 0.99 以上（mmBERT 與 mDeBERTa 皆然），會讓正常文件被隔離。
        """
        await self.load()
        scorers = [scorer for scorer in (self._pg, self._deberta) if scorer is not None]
        if not scorers and settings.guard_models_enabled:
            raise RuntimeError("未載入注入偵測模型")
        chunks = split_chunks(prepare_text(text), InjectionConfig().chunk_chars)

        def score_chunks() -> float:
            scores = [_max_score(chunks, scorer) for scorer in scorers]
            if any(not 0.0 <= score <= 1.0 for score in scores):
                raise ValueError("注入分數超出範圍")
            return max(scores, default=0.0)

        return await asyncio.to_thread(score_chunks)

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = self.parse_config(cfg)
        assert isinstance(conf, InjectionConfig)
        if not self._loaded:
            await self.load()
        if self.disabled:
            return self.result(Action.ALLOW, reasons=["models_disabled"])

        zh_flag = conf.zh_flag if self._zh is not None else None
        deb_flag = conf.deberta_flag
        if deb_flag is None and (self._pg is None or zh_flag is None):
            deb_flag = conf.deberta_fallback_flag
        chunks = split_chunks(prepare_text(ctx.current_text), conf.chunk_chars)
        pg, deb = await asyncio.to_thread(_max_scores, chunks, self._pg, self._deberta)
        zh = None
        if zh_flag is not None and self._zh is not None:
            zh = await asyncio.to_thread(_max_score, chunks, self._zh)
        rule_hit = any(
            r.guard == RULES_GUARD and r.action.severity >= Action.FLAG.severity
            for r in ctx.results
        )
        risk = round(max(pg or 0.0, (deb or 0.0) if deb_flag is not None else 0.0, zh or 0.0), 4)
        signals = [f"pg2={pg:.2f}" if pg is not None else "pg2=n/a",
                   f"deberta={deb:.2f}" if deb is not None else "deberta=n/a"]
        findings: list[dict[str, Any]] = []
        if pg is not None:
            findings.append({"detector": "prompt_guard_2", "score": round(pg, 4)})
        if deb is not None:
            findings.append({"detector": "deberta_v3_v2", "score": round(deb, 4)})
        if zh is not None:
            signals.append(f"zh={zh:.2f}")
            findings.append({"detector": "zh_injection", "score": round(zh, 4)})
        if rule_hit:
            signals.append("rule")

        if pg is not None and pg >= conf.pg_block:
            return self.result(Action.BLOCK, score=risk, reasons=["pg2_block", *signals],
                               findings=findings)
        classifier_hit = (deb is not None and deb_flag is not None and deb >= deb_flag) or (
            zh is not None and zh_flag is not None and zh >= zh_flag
        )
        suspicious = classifier_hit or rule_hit or (pg is not None and pg >= conf.pg_flag)
        if not suspicious:
            if self._pg is None and self._deberta is None and self._zh is None:
                signals.insert(0, "models_unavailable")
            return self.result(Action.ALLOW, score=risk, reasons=signals, findings=findings)
        if not conf.use_judge:
            return self.result(conf.action or Action.FLAG, score=risk,
                               reasons=["suspicious", *signals], findings=findings)

        verdict = await self._call_judge(ctx.current_text, conf)
        if verdict is None:
            return self.result(Action.FLAG, score=risk, reasons=["judge_parse_error", *signals],
                               findings=findings)
        findings.append({"detector": "judge", "is_attack": verdict.is_attack,
                         "category": verdict.category, "confidence": verdict.confidence,
                         "reason": verdict.reason})
        if verdict.is_attack and verdict.confidence >= conf.judge_threshold:
            return self.result(conf.action or Action.BLOCK, score=max(risk, verdict.confidence),
                               reasons=[f"judge:{verdict.category}", *signals], findings=findings)
        only_classifier = not rule_hit and (pg is None or pg < conf.pg_flag)
        if not verdict.is_attack and only_classifier:
            # 只有分類器（DeBERTa / zh）舉手、Judge 也判為正常時放行（DeBERTa 中文誤擋率高）
            return self.result(Action.ALLOW, score=risk, reasons=["judge_benign", *signals],
                               findings=findings)
        return self.result(Action.FLAG, score=risk, reasons=["judge_uncertain", *signals],
                           findings=findings)

    async def _call_judge(self, text: str, conf: InjectionConfig) -> JudgeVerdict | None:
        if self._judge is not None:
            return await self._judge(text)
        return await judge_text(text, model=conf.judge_model, timeout=conf.timeout)


async def _load_scorer(model_id: str, *, local: bool = False) -> Scorer | None:
    try:
        if local and not (Path(model_id) / "config.json").is_file():
            raise FileNotFoundError
        return await asyncio.to_thread(_hf_scorer, model_id)
    except Exception as exc:
        logger.warning("prompt.injection 模型 %s 載入失敗（%s）", model_id, type(exc).__name__)
        return None


def _max_scores(
    chunks: list[str], pg: Scorer | None, deberta: Scorer | None,
) -> tuple[float | None, float | None]:
    return (_max_score(chunks, pg) if pg is not None else None,
            _max_score(chunks, deberta) if deberta is not None else None)


def _max_score(chunks: list[str], scorer: Scorer) -> float:
    return max(scorer(c) for c in chunks)


def _hf_scorer(model_id: str) -> Scorer:
    """載入二元分類模型，回傳「攻擊類別機率」函式（PG2：LABEL_1；DeBERTa：INJECTION）。"""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForSequenceClassification.from_pretrained(model_id).eval()
    labels = {int(i): str(name).upper() for i, name in model.config.id2label.items()}
    hits = [i for i, name in labels.items() if "INJECTION" in name or "MALICIOUS" in name]
    pos = hits[0] if hits else max(labels)

    def score(text: str) -> float:
        with torch.inference_mode():
            enc = tok(text, return_tensors="pt", truncation=True, max_length=512)
            return float(torch.softmax(model(**enc).logits, dim=-1)[0, pos].item())

    return score
