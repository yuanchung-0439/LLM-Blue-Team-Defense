"""OpenAI Chat Completions 相容的請求、回應與串流 schema。"""

from __future__ import annotations

import time
from difflib import Match, SequenceMatcher
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.guards.base import Action, Stage

if TYPE_CHECKING:
    from app.pipeline.context import GuardContext, TextRevision

__all__ = [
    "ChatChunk",
    "ChatRequest",
    "ChatResponse",
    "GuardRequestOptions",
    "GuardSummary",
    "RedactionSpan",
    "summarize_guard_context",
]

ChatRole = Literal["system", "user", "assistant", "tool"]
FinishReason = Literal["stop", "length", "tool_calls", "content_filter", "function_call"]


class OpenAIModel(BaseModel):
    """保留 OpenAI 未來增加的欄位，避免相容端點過度拒絕請求。"""

    model_config = ConfigDict(extra="allow")


class ChatMessage(OpenAIModel):
    role: ChatRole
    content: str | list[dict[str, Any]] | None = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class GuardRequestOptions(OpenAIModel):
    """Gateway 專用、且不傳給上游模型的請求選項。"""

    session_id: str | None = None
    use_rag: bool = False
    policy_override: dict[str, Any] | None = None


class ChatRequest(OpenAIModel):
    model: str
    messages: list[ChatMessage] = Field(min_length=1)
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = Field(default=None, gt=0)
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict[str, Any] | None = None
    x_guard: GuardRequestOptions | None = None


class ResponseMessage(OpenAIModel):
    role: Literal["assistant"] = "assistant"
    content: str | None = None
    refusal: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class ChatChoice(OpenAIModel):
    index: int
    message: ResponseMessage
    finish_reason: FinishReason | None


class Usage(OpenAIModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class TriggeredGuard(BaseModel):
    guard: str
    action: Action
    reasons: list[str] = Field(default_factory=list)


class GuardLatency(BaseModel):
    guards: float = 0.0
    llm: float = 0.0
    total: float = 0.0


class RedactionSpan(BaseModel):
    entity: str
    start: int
    end: int


class GuardSummary(BaseModel):
    request_id: str
    decision: Action
    policy_version: int | None = None
    triggered: list[TriggeredGuard] = Field(default_factory=list)
    latency_ms: GuardLatency = Field(default_factory=GuardLatency)
    redacted_input: str | None = None
    redactions: list[RedactionSpan] = Field(default_factory=list)


class ChatResponse(OpenAIModel):
    id: str
    object: Literal["chat.completion"] = "chat.completion"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str
    choices: list[ChatChoice]
    usage: Usage = Field(default_factory=Usage)
    x_guard: GuardSummary

    @classmethod
    def from_ctx(
        cls,
        ctx: GuardContext,
        *,
        model: str = "guarded-model",
    ) -> ChatResponse:
        """把已完成 Output Pipeline 的 context 轉成標準成功回應。"""
        usage = Usage.model_validate(ctx.usage) if ctx.usage is not None else Usage()
        return cls(
            id=f"chatcmpl-{ctx.request_id}",
            model=model,
            choices=[
                ChatChoice(
                    index=0,
                    message=ResponseMessage(content=ctx.llm_output or ""),
                    finish_reason="stop",
                )
            ],
            usage=usage,
            x_guard=summarize_guard_context(ctx),
        )

    @classmethod
    def refusal(
        cls,
        ctx: GuardContext,
        *,
        model: str = "guard-refusal",
        message: str = "抱歉，我無法協助處理這項請求。",
    ) -> ChatResponse:
        """建立 HTTP 200、但以 `content_filter` 表示阻擋的安全拒答。"""
        return cls(
            id=f"chatcmpl-{ctx.request_id}",
            model=model,
            choices=[
                ChatChoice(
                    index=0,
                    message=ResponseMessage(content=message, refusal=message),
                    finish_reason="content_filter",
                )
            ],
            x_guard=summarize_guard_context(ctx, forced_decision=Action.BLOCK),
        )


class ChunkDelta(OpenAIModel):
    role: Literal["assistant"] | None = None
    content: str | None = None
    refusal: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class ChunkChoice(OpenAIModel):
    index: int
    delta: ChunkDelta
    finish_reason: FinishReason | None = None


class ChatChunk(OpenAIModel):
    id: str
    object: Literal["chat.completion.chunk"] = "chat.completion.chunk"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str
    choices: list[ChunkChoice]
    usage: Usage | None = None
    x_guard: GuardSummary | None = None


def summarize_guard_context(
    ctx: GuardContext, *, forced_decision: Action | None = None
) -> GuardSummary:
    triggered = [
        TriggeredGuard(guard=result.guard, action=result.action, reasons=result.reasons)
        for result in ctx.results
        if result.action is not Action.ALLOW
    ]
    guard_ms = sum(result.latency_ms for result in ctx.results)
    decision = forced_decision or Action.worst(*(result.action for result in ctx.results))
    input_blocked = any(
        result.action is Action.BLOCK and result.stage in (Stage.INPUT, Stage.DLP, Stage.PROMPT)
        for result in ctx.results
    )
    return GuardSummary(
        request_id=ctx.request_id,
        decision=decision,
        policy_version=_policy_version(ctx.policy),
        triggered=triggered,
        latency_ms=GuardLatency(guards=guard_ms, total=guard_ms),
        redacted_input=None if input_blocked else _user_visible_input(ctx),
        redactions=[] if input_blocked else _input_redactions(ctx),
    )


_TEMPLATE_GUARD = "prompt.template"


def _content_revisions(ctx: GuardContext) -> list[TextRevision]:
    """套用 Prompt 模板之前的改寫；模板包裝與跳脫是給模型看的結構，不回傳給使用者。"""
    revisions = list(ctx.revisions)
    for i, revision in enumerate(revisions):
        if revision.guard == _TEMPLATE_GUARD:
            return revisions[:i]
    return revisions


def _user_visible_input(ctx: GuardContext) -> str:
    revisions = _content_revisions(ctx)
    return revisions[-1].text if revisions else ctx.original_text


def _input_redactions(ctx: GuardContext) -> list[RedactionSpan]:
    revisions = _content_revisions(ctx)
    index = next(
        (i for i in reversed(range(len(revisions))) if revisions[i].guard == "dlp.pii"),
        None,
    )
    if index is None:
        return []

    revision = revisions[index]
    result = next(
        (r for r in reversed(ctx.results) if r.guard == revision.guard
         and r.modified_text == revision.text),
        None,
    )
    if result is None:
        return []
    spans = [
        RedactionSpan(entity=f["entity"], start=f["masked_start"], end=f["masked_end"])
        for f in result.findings
        if "masked_start" in f and "masked_end" in f
    ]
    previous = revision.text
    for later in revisions[index + 1:]:
        spans = _remap_redactions(previous, later.text, spans)
        previous = later.text
    return spans


def _remap_redactions(
    before: str, after: str, spans: list[RedactionSpan]
) -> list[RedactionSpan]:
    """其他 Guard 再次改寫文字後，重新定位遮罩區段；找不到的區段捨棄。"""
    if not spans:
        return []
    remapped: list[RedactionSpan] = []
    matching_blocks: list[Match] | None = None
    for span in spans:
        replacement = before[span.start:span.end]
        start = after.find(replacement)
        if start == -1:
            continue
        # 唯一的遮罩文字可以直接定位，重複時以周圍文字對齊。
        if before.find(replacement) != before.rfind(replacement) or start != after.rfind(
            replacement
        ):
            if matching_blocks is None:
                matching_blocks = SequenceMatcher(None, before, after).get_matching_blocks()
            block = next(
                (m for m in matching_blocks if m.a <= span.start and span.end <= m.a + m.size),
                None,
            )
            if block is None:
                continue
            start = span.start + block.b - block.a
        remapped.append(
            RedactionSpan(entity=span.entity, start=start, end=start + len(replacement))
        )
    return sorted(remapped, key=lambda span: span.start)


def _policy_version(policy: Any) -> int | None:
    if policy is None:
        return None
    value = policy.get("version") if isinstance(policy, dict) else getattr(policy, "version", None)
    return value if isinstance(value, int) else None
