"""OpenAI Chat Completions 相容的請求、回應與串流 schema。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.guards.base import Action

if TYPE_CHECKING:
    from app.pipeline.context import GuardContext

__all__ = [
    "ChatChunk",
    "ChatRequest",
    "ChatResponse",
    "GuardRequestOptions",
    "GuardSummary",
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


class GuardSummary(BaseModel):
    request_id: str
    decision: Action
    policy_version: int | None = None
    triggered: list[TriggeredGuard] = Field(default_factory=list)
    latency_ms: GuardLatency = Field(default_factory=GuardLatency)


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
            x_guard=_summary_from_context(ctx),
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
            x_guard=_summary_from_context(ctx, forced_decision=Action.BLOCK),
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


def _summary_from_context(
    ctx: GuardContext, *, forced_decision: Action | None = None
) -> GuardSummary:
    triggered = [
        TriggeredGuard(guard=result.guard, action=result.action, reasons=result.reasons)
        for result in ctx.results
        if result.action is not Action.ALLOW
    ]
    guard_ms = sum(result.latency_ms for result in ctx.results)
    decision = forced_decision or Action.worst(*(result.action for result in ctx.results))
    policy_version = _policy_version(ctx.policy)
    return GuardSummary(
        request_id=ctx.request_id,
        decision=decision,
        policy_version=policy_version,
        triggered=triggered,
        latency_ms=GuardLatency(guards=guard_ms, total=guard_ms),
    )


def _policy_version(policy: Any) -> int | None:
    if policy is None:
        return None
    value = policy.get("version") if isinstance(policy, dict) else getattr(policy, "version", None)
    return value if isinstance(value, int) else None
