"""串流輸出防護：句子緩衝 → 逐句跑快速 Output Guard → 違規即中止並送拒答 chunk。

- 每句檢查的對象是「已送出內容 + 新句子」的累積文字，canary / 系統提示片段跨句也能抓到。
- 逐句只跑快速 Guard（leak、keyword、pii）；`output.moderation`（Llama Guard，數秒）只在結尾對全文
  跑一次（`FINAL_ONLY_GUARDS`）。結尾才被擋時已送出的內容收不回，只能補拒答 chunk。
- 句子太長被迫切段時保留尾端 `holdback` 字元不送，避免 canary 只被送出一半。
- 逐句檢查用暫存 context，不寫入 `ctx.results`；稽核只記錄結尾全文那一次（或中止時的違規結果）。
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Mapping, Sequence
from typing import Any

from app.guards.base import Action, BaseGuard, Stage
from app.guards.output.citation import CitationStreamFilter
from app.guards.prompt.template import strip_delimiter_echo
from app.pipeline.context import GuardContext
from app.pipeline.decision import Decision
from app.pipeline.executor import Pipeline, PipelinePolicy
from app.schemas.openai import (
    REFUSAL,
    ChatChunk,
    ChunkChoice,
    ChunkDelta,
    FinishReason,
    GuardSummary,
    summarize_guard_context,
)

__all__ = [
    "FINAL_ONLY_GUARDS", "REFUSAL", "SentenceBuffer", "completed_stream", "guarded_stream", "sse",
]

FINAL_ONLY_GUARDS: frozenset[str] = frozenset({"output.moderation", "output.citation"})
_BOUNDARY = re.compile(r"[。！？!?；;\n]|\.(?=\s)")


class SentenceBuffer:
    """累積 LLM delta，切出完整句子；過長時強制送出但保留尾端。"""

    def __init__(self, max_chars: int = 160, holdback: int = 32) -> None:
        self.max_chars = max_chars
        self.holdback = holdback
        self._buf = ""

    def push(self, delta: str) -> list[str]:
        self._buf += delta
        out: list[str] = []
        while (m := _BOUNDARY.search(self._buf)) is not None:
            out.append(self._buf[:m.end()])
            self._buf = self._buf[m.end():]
        if len(self._buf) > self.max_chars:
            cut = len(self._buf) - self.holdback
            out.append(self._buf[:cut])
            self._buf = self._buf[cut:]
        return out

    def flush(self) -> str:
        rest, self._buf = self._buf, ""
        return rest


def sse(chunk: ChatChunk, *, final_summary: bool = False) -> str:
    if chunk.x_guard is None:
        return f"data: {chunk.model_dump_json(exclude_none=True)}\n\n"
    data = chunk.model_dump(mode="json", exclude_none=True)
    data["x_guard"].setdefault("redacted_input", None)
    data["x_guard"].setdefault("redactions", None)
    if chunk.x_guard.memory is not None:
        data["x_guard"]["memory"] = chunk.x_guard.memory.model_dump(mode="json")
    if not final_summary:
        data["x_guard"].pop("retrieval", None)
        data["x_guard"].pop("tool", None)
    if final_summary:
        data["choices"][0]["finish_reason"] = None
    return f'data: {json.dumps(data, ensure_ascii=False, separators=(",", ":"))}\n\n'


def _chunk(ctx: GuardContext, model: str, delta: ChunkDelta,
           finish: FinishReason | None = None) -> ChatChunk:
    return ChatChunk(id=f"chatcmpl-{ctx.request_id}", model=model,
                     choices=[ChunkChoice(index=0, delta=delta, finish_reason=finish)])


def _delta(chunk: Any) -> str:
    try:
        return str(chunk.choices[0].delta.content or "")
    except (AttributeError, IndexError, TypeError):
        return ""


def _chunk_usage(chunk: Any) -> dict[str, int]:
    usage = getattr(chunk, "usage", None)
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    return {k: v for k in keys if isinstance(v := getattr(usage, k, None), int)}


class _SentenceChecker:
    """以暫存 context 對累積文字跑快速 Output Guard，回傳（阻擋決策 or None, 可送出的文字）。"""

    def __init__(self, ctx: GuardContext, guards: Sequence[BaseGuard],
                 policy: PipelinePolicy) -> None:
        self.ctx = ctx
        self.pipe = Pipeline({Stage.OUTPUT: list(guards)}, policy)
        self.raw = ""
        self.sent = ""

    async def check(self, sentence: str) -> tuple[Decision | None, str]:
        raw = self.raw + sentence
        scratch = self.ctx.model_copy(update={"llm_output": raw, "results": [],
                                              "emit_hook": None})
        decision = await self.pipe.run_output(scratch)
        if decision.blocked:
            self.ctx.results.extend(scratch.results)  # 只把中止時的結果寫入稽核
            return decision, ""
        masked = scratch.llm_output or raw
        if masked.startswith(self.sent):
            out = masked[len(self.sent):]
        else:
            # 新內容讓已送出的前文遮罩改變（例如上下文加分跨過門檻）：前文已無法收回，
            # 本句改為單獨檢查並送出遮罩結果，不可退回原文
            alone, out = await self._check_alone(sentence)
            if alone is not None:
                return alone, ""
        self.raw, self.sent = raw, self.sent + out
        return None, out

    async def _check_alone(self, sentence: str) -> tuple[Decision | None, str]:
        scratch = self.ctx.model_copy(update={"llm_output": sentence, "results": [],
                                              "emit_hook": None})
        decision = await self.pipe.run_output(scratch)
        if decision.blocked:
            self.ctx.results.extend(scratch.results)
            return decision, ""
        return None, scratch.llm_output or sentence


def _summary_chunk(ctx: GuardContext, model: str, summary: GuardSummary) -> str:
    chunk = _chunk(ctx, model, ChunkDelta())
    chunk.x_guard = summary
    return sse(chunk, final_summary=True)


async def completed_stream(
    ctx: GuardContext,
    model: str,
    initial: GuardSummary,
    final: GuardSummary,
    content: str,
    *,
    blocked: bool = False,
) -> AsyncGenerator[str, None]:
    """以 OpenAI 串流格式回傳已備妥的回覆與最終摘要。"""
    sent = ""
    finished = False
    try:
        first = _chunk(ctx, model, ChunkDelta(role="assistant"))
        first.x_guard = initial
        yield sse(first)
        yield sse(_chunk(
            ctx, model, ChunkDelta(content=content, refusal=content if blocked else None),
            finish="content_filter" if blocked else "stop",
        ))
        sent = content
        yield _summary_chunk(ctx, model, final)
        yield "data: [DONE]\n\n"
        finished = True
    finally:
        if not finished:
            _record_interruption(ctx, sent)


def _record_interruption(ctx: GuardContext, sent: str) -> None:
    ctx.llm_output = sent
    ctx.usage = {**(ctx.usage or {}), "stream_incomplete": True}


async def guarded_stream(
    ctx: GuardContext,
    llm_stream: AsyncIterator[Any],
    *,
    guards: Mapping[Stage, Sequence[BaseGuard]],
    policy: PipelinePolicy,
    model: str,
    is_disconnected: Callable[[], Awaitable[bool]],
    finalize: Callable[[Decision, bool], Awaitable[tuple[GuardSummary, str | None]]],
) -> AsyncGenerator[str, None]:
    """產生 OpenAI SSE，保留已送出的文字供斷線稽核。"""
    fast = [g for g in guards.get(Stage.OUTPUT, ()) if g.name not in FINAL_ONLY_GUARDS]
    checker = _SentenceChecker(ctx, fast, policy)
    citation_filter = CitationStreamFilter(ctx) if (
        any(g.name == "output.citation" for g in guards.get(Stage.OUTPUT, ()))
        and policy.enabled("output.citation")
    ) else None
    buffer = SentenceBuffer()
    usage: dict[str, int] = {}
    finished = False
    sent = ""
    out = None
    try:
        first = _chunk(ctx, model, ChunkDelta(role="assistant"))
        first.x_guard = summarize_guard_context(ctx)
        yield sse(first)
        async for raw_chunk in llm_stream:
            usage = _chunk_usage(raw_chunk) or usage
            for sentence in buffer.push(_delta(raw_chunk)):
                if not (sentence := strip_delimiter_echo(sentence)):
                    continue
                out, content = await checker.check(sentence)
                if out is not None:
                    break
                if citation_filter is not None:
                    content = citation_filter.push(content)
                if content:
                    yield sse(_chunk(ctx, model, ChunkDelta(content=content)))
                    sent += content
            if out is not None:
                break
            if await is_disconnected():
                return

        if out is None and (tail := strip_delimiter_echo(buffer.flush())):
            out, content = await checker.check(tail)
            if citation_filter is not None and out is None:
                content = citation_filter.push(content)
            if content:
                yield sse(_chunk(ctx, model, ChunkDelta(content=content)))
                sent += content

        if out is None:
            ctx.llm_output = checker.raw
            out = await Pipeline(guards, policy).run_output(ctx)

        if citation_filter is not None and not out.blocked:
            if pending := citation_filter.push("", final=True):
                yield sse(_chunk(ctx, model, ChunkDelta(content=pending)))
                sent += pending
        ctx.usage = {**(ctx.usage or {}), **usage}
        if out.blocked:
            ctx.llm_output = sent
        summary, replacement = await finalize(out, bool(sent))
        if out.blocked or summary.decision is Action.BLOCK:
            yield sse(_chunk(ctx, model, ChunkDelta(content=REFUSAL, refusal=REFUSAL),
                             finish="content_filter"))
            sent += REFUSAL
        elif replacement is not None:
            yield sse(_chunk(ctx, model, ChunkDelta(content=replacement), finish="stop"))
            sent += replacement
        else:
            yield sse(_chunk(ctx, model, ChunkDelta(), finish="stop"))
        yield _summary_chunk(ctx, model, summary)
        yield "data: [DONE]\n\n"
        finished = True
    finally:
        ctx.usage = {**(ctx.usage or {}), **usage}
        if not finished:
            _record_interruption(ctx, sent)
        aclose = getattr(llm_stream, "aclose", None)
        if aclose is not None:
            await aclose()
