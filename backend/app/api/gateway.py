"""OpenAI 相容 Gateway：`POST /v1/chat/completions`。

流程（docs/01 §2）：
驗證呼叫者 → 建立 GuardContext → ①②③ 輸入層 → 被擋則回安全拒答（不呼叫 LLM）
→ ⑦ 記憶層 → 呼叫 LLM → ⑥ 輸出層 → BackgroundTasks 非同步寫入稽核（ADR-5）。

- 被擋時回 HTTP 200 + `finish_reason="content_filter"`；限流（`input.rate_limit`）例外，
  回 429 + `Retry-After`，讓呼叫端可依標準方式退避。
- 每個回應都帶 `X-Request-ID`，可用來查詢事件細節。
- 串流（`stream=true`）：輸入層同上；通過後以 OpenAI chunk 格式回 SSE，輸出逐句檢查
  （`pipeline/stream_guard.py`），違規即中止並送 `content_filter` 拒答 chunk。
"""

from __future__ import annotations

import ipaddress
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from uuid import UUID

from anyio import CancelScope
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import aliased
from starlette.types import Receive, Scope, Send

from app.core.config import settings
from app.core.deps import AuthenticatedCaller, Session, get_caller
from app.db.models import PolicyVersion, Tenant
from app.db.session import async_session_factory
from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.guards.prompt.template import strip_delimiter_echo
from app.guards.runtime.risk import RiskTracker
from app.guards.tool.policy import get_tool_guard
from app.pipeline.context import GuardContext, build_context
from app.pipeline.decision import Decision, aggregate
from app.pipeline.executor import Pipeline
from app.pipeline.stream_guard import completed_stream, guarded_stream
from app.policy.defaults import get_default
from app.policy.engine import PolicyEngine
from app.policy.models import PolicySnapshot, ReviewPolicy
from app.review import service as review_service
from app.review.risk import assess
from app.schemas.openai import (
    REFUSAL,
    ChatRequest,
    ChatResponse,
    GuardSummary,
    summarize_guard_context,
)
from app.services import audit, llm_client
from app.tools.round import run_tool_round

__all__ = ["router"]

router = APIRouter(prefix="/v1", tags=["gateway"])
Caller = Annotated[AuthenticatedCaller, Depends(get_caller)]
RATE_LIMIT_GUARD = "input.rate_limit"
_REVIEW_PENDING = "這則訊息需要人工審查，審查完成後會在這裡顯示回覆。"
# 工具由伺服器定義並經 Tool Guard 檢查，不轉送客戶端自帶的 tools／tool_choice
_PASSTHROUGH = ("temperature", "max_tokens")


class GuardCheckRequest(BaseModel):
    """不呼叫模型的單次 Pipeline 檢查。"""

    text: str
    stages: list[Stage] = Field(default_factory=lambda: [Stage.INPUT, Stage.DLP, Stage.PROMPT])
    direction: Literal["input", "output"] = "input"
    policy_version: int | None = Field(default=None, ge=0)
    disabled_guards: set[str] = Field(default_factory=set)


class GuardCheckResponse(BaseModel):
    """評測端點的決策與逐 Guard 結果。"""

    decision: Action
    results: list[GuardResult]
    latency_ms: float
    policy_version: int | None = None


@dataclass(frozen=True)
class _CheckPolicy:
    """評測用：在策略快照之外再停用指定 Guard（消融實驗），且不短路以取得每層結果。"""

    snapshot: PolicySnapshot
    disabled: frozenset[str]
    fail_fast: bool = False

    @property
    def version(self) -> int:
        return self.snapshot.version

    @property
    def on_error(self) -> Literal["fail_open", "fail_closed"]:
        return self.snapshot.on_error

    def enabled(self, guard_name: str) -> bool:
        return guard_name not in self.disabled and self.snapshot.enabled(guard_name)

    def cfg(self, guard_name: str) -> dict[str, Any]:
        return self.snapshot.cfg(guard_name)


@router.post("/guard/check", response_model=GuardCheckResponse)
async def guard_check(
    body: GuardCheckRequest, request: Request, caller: Caller, session: Session
) -> GuardCheckResponse:
    """只執行指定防禦層；供評測與外部整合使用。"""
    started = time.perf_counter()
    policy = await _check_policy(body, caller, session, request)
    ctx = GuardContext(
        request_id="guard-check",
        tenant_id=caller.tenant_id,
        user_id=caller.user_id,
        caller_role=caller.role,
        messages=[{"role": "user", "content": body.text}],
        original_text=body.text,
        llm_output=body.text if body.direction == "output" else None,
        policy=policy.snapshot,
    )
    guards: dict[Stage, list[BaseGuard]] = getattr(request.app.state, "guards", {})
    pipe = Pipeline(guards, policy)
    start = len(ctx.results)
    for stage in body.stages:
        if stage is not Stage.MEMORY:
            await pipe.run_stage(stage, ctx)
    decision = aggregate(ctx.results[start:])
    return GuardCheckResponse(
        decision=decision.action,
        results=ctx.results[start:],
        latency_ms=(time.perf_counter() - started) * 1000,
        policy_version=policy.version,
    )


def _risk_tracker(request: Request) -> RiskTracker | None:
    return getattr(request.app.state, "risk_tracker", None)


async def caller_policy(request: Request, caller: AuthenticatedCaller) -> PolicySnapshot:
    """呼叫者的策略：一般為 tenant 啟用策略；被 Runtime 自動升級的使用者改用 strict。"""
    tracker = _risk_tracker(request)
    if tracker is None:
        return await active_policy(request, caller.tenant_id)
    return await tracker.policy_for(caller.tenant_id, caller.user_id,
                                    lambda: active_policy(request, caller.tenant_id))


async def active_policy(request: Request, tenant_id: str) -> PolicySnapshot:
    """取得 tenant 目前啟用的策略；引擎未初始化（測試）時用 balanced 預設。"""
    engine: PolicyEngine | None = getattr(request.app.state, "policy_engine", None)
    return await engine.get_active(tenant_id) if engine else get_default("balanced")


async def _check_policy(
    body: GuardCheckRequest, caller: AuthenticatedCaller, session: Session, request: Request
) -> _CheckPolicy:
    if body.policy_version is None:
        snapshot = await active_policy(request, caller.tenant_id)
        return _CheckPolicy(snapshot, frozenset(body.disabled_guards))
    try:
        tenant_id = UUID(caller.tenant_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="找不到指定策略版本") from error
    active = aliased(PolicyVersion)
    version = await session.scalar(
        select(PolicyVersion)
        .join(active, PolicyVersion.policy_id == active.policy_id)
        .join(Tenant, Tenant.active_policy_version_id == active.id)
        .where(
            Tenant.id == tenant_id,
            PolicyVersion.version == body.policy_version,
        )
    )
    if version is None:
        raise HTTPException(status_code=404, detail="找不到指定策略版本")
    snapshot = PolicySnapshot.model_validate(
        {**(version.config or {}), "id": version.id, "version": version.version})
    return _CheckPolicy(snapshot, frozenset(body.disabled_guards))


@router.post("/chat/completions", response_model=ChatResponse)
async def chat_completions(
    body: ChatRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    caller: Caller,
) -> ChatResponse | JSONResponse | StreamingResponse:
    t0 = time.perf_counter()
    model = body.model if body.model is not None else settings.default_model
    # 請求開頭取得一次策略快照，整個請求固定使用此版本（ADR-7）
    ctx = await build_context(body, caller, policy=await caller_policy(request, caller))
    response.headers["X-Request-ID"] = ctx.request_id
    guards: dict[Stage, list[BaseGuard]] = getattr(request.app.state, "guards", {})
    pipe = Pipeline(guards, ctx.policy)

    def persist_later(*, upsert_request: bool = False) -> None:
        background.add_task(
            audit.persist,
            ctx,
            model=model,
            api_key_id=caller.api_key_id,
            client_ip=_client_ip(request),
            upsert_request=upsert_request,
        )
        if (tracker := _risk_tracker(request)) is not None:
            background.add_task(tracker.record, ctx)

    decision = await pipe.run_input(ctx)
    if not decision.blocked:
        input_results = ctx.results[:]
        await pipe.run_stage(Stage.MEMORY, ctx)
        start = len(ctx.results)
        await pipe.run_stage(Stage.RETRIEVAL, ctx)
        decision = aggregate(input_results + ctx.results[start:])
    if decision.blocked:
        _record_total(ctx, t0)
        persist_later()
        if body.stream and decision.guard != RATE_LIMIT_GUARD:
            blocked_summary = summarize_guard_context(ctx, forced_decision=Action.BLOCK)
            final = blocked_summary.model_copy(
                update={"risk_level": "low", "pending_review": False},
            )
            return GuardedStreamingResponse(
                completed_stream(ctx, model, blocked_summary, final, REFUSAL, blocked=True),
                media_type=_SSE, headers={"X-Request-ID": ctx.request_id}, background=background,
            )
        return _blocked_response(ctx, decision, model, background)

    tool_guard = get_tool_guard(guards)
    if tool_guard is not None and ctx.policy.enabled(tool_guard.name):
        await run_tool_round(ctx, tool_guard)

    cfg = ctx.policy.review
    buffered = False
    if body.stream and cfg.enabled:
        input_risk = assess(ctx, decision, Decision(), cfg).level
        buffered = ((input_risk == "medium" and cfg.medium_mode == "hold")
                    or (input_risk == "high" and cfg.high_mode == "hold"))
    initial = summarize_guard_context(ctx) if buffered else None
    t_llm = time.perf_counter()
    try:
        kwargs = {**_llm_kwargs(body), "fallback_model": settings.fallback_model or None}
        if body.stream and not buffered:
            kwargs.update(stream=True, stream_options={"include_usage": True})
        resp = await llm_client.chat(model, ctx.final_messages(), **kwargs)
    except Exception as e:
        # 不用 HTTPException：例外回應不會執行 BackgroundTasks，這筆請求就不會留下稽核紀錄
        _record_total(ctx, t0)
        persist_later()
        return JSONResponse(
            status_code=502,
            content={
                "detail": f"上游模型呼叫失敗：{type(e).__name__}",
                "request_id": ctx.request_id,
            },
            headers={"X-Request-ID": ctx.request_id},
            background=background,
        )
    if body.stream and not buffered:
        persist_later(upsert_request=True)
        return GuardedStreamingResponse(
            _stream_body(ctx, resp, request, guards, model, t0, t_llm, caller.api_key_id, decision),
            media_type=_SSE, headers={"X-Request-ID": ctx.request_id}, background=background,
        )
    ctx.llm_output = strip_delimiter_echo(_content(resp))
    ctx.usage = {**_usage(resp), "latency_ms": round((time.perf_counter() - t_llm) * 1000)}

    out = await pipe.run_output(ctx)
    _record_total(ctx, t0)
    summary, replacement = await _review_reply(
        ctx, decision, out, model=model, client_ip=_client_ip(request),
        api_key_id=caller.api_key_id, hold=buffered,
    )
    persist_later(upsert_request=summary.review_task_id is not None)
    if initial is not None:
        content = REFUSAL if out.blocked else (
            replacement if replacement is not None else ctx.llm_output or ""
        )
        return GuardedStreamingResponse(
            completed_stream(
                ctx, model, initial, summary, content, blocked=summary.decision is Action.BLOCK,
            ),
            media_type=_SSE, headers={"X-Request-ID": ctx.request_id}, background=background,
        )
    if out.blocked:
        return _blocked_response(ctx, out, model, background)
    if summary.decision is Action.BLOCK:
        refusal = ChatResponse.refusal(ctx, model=model)
        refusal.x_guard = summary
        return refusal
    completion = ChatResponse.from_ctx(ctx, model=model)
    completion.x_guard = summary
    if replacement is not None:
        completion.choices[0].message.content = replacement
    return completion


async def _review_reply(
    ctx: GuardContext,
    decision_in: Decision,
    decision_out: Decision,
    *,
    model: str,
    client_ip: str | None,
    api_key_id: str | None,
    sent: bool = False,
    hold: bool = False,
) -> tuple[GuardSummary, str | None]:
    cfg: ReviewPolicy = ctx.policy.review
    risk = assess(ctx, decision_in, decision_out, cfg)
    summary = summarize_guard_context(ctx)
    summary.risk_level = risk.level
    summary.pending_review = False
    if not cfg.enabled or risk.level == "low":
        return summary, None

    mode = cfg.high_mode if risk.level == "high" else cfg.medium_mode
    if sent:
        mode = "post"
    elif hold:
        mode = "hold"
    request_row = await audit.request_record(
        ctx, model=model, client_ip=client_ip, api_key_id=api_key_id,
    )
    async with async_session_factory() as session:
        task, reused_rejection = await review_service.create_task(
            session, ctx, request_row, risk, mode, cfg, allow_reuse=not sent,
        )
    summary.review_task_id = str(task.id)
    if task.reused_from is not None:
        summary.reused_review_id = str(task.reused_from)
        if reused_rejection:
            summary.decision = Action.BLOCK
        return summary, task.final_reply
    if task.mode == "hold":
        summary.pending_review = True
        return summary, _REVIEW_PENDING
    return summary, None


_SSE = "text/event-stream"


class GuardedStreamingResponse(StreamingResponse):
    """寫入 SSE 失敗時也立即關閉迭代器，以完成稽核。"""

    def __init__(
        self, stream: AsyncGenerator[str, None], *, media_type: str,
        headers: dict[str, str] | None = None, background: BackgroundTasks | None = None,
    ) -> None:
        super().__init__(stream, media_type=media_type, headers=headers, background=background)
        self._stream = stream

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        background, self.background = self.background, None
        try:
            await super().__call__(scope, receive, send)
        finally:
            if background is not None:
                with CancelScope(shield=True):
                    await background()

    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            with CancelScope(shield=True):
                await self._stream.aclose()


async def _stream_body(
    ctx: GuardContext, llm_stream: Any, request: Request,
    guards: dict[Stage, list[BaseGuard]], model: str, t0: float, t_llm: float,
    api_key_id: str | None, decision_in: Decision,
) -> AsyncGenerator[str, None]:
    """串流回應本體；結束、中止或客戶端斷線時都寫入稽核。"""
    client_ip = _client_ip(request)

    async def finalize(out: Decision, sent: bool) -> tuple[GuardSummary, str | None]:
        assert ctx.usage is not None
        ctx.usage["latency_ms"] = round((time.perf_counter() - t_llm) * 1000)
        _record_total(ctx, t0)
        summary, content = await _review_reply(
            ctx, decision_in, out,
            model=model, client_ip=client_ip, api_key_id=api_key_id, sent=sent,
        )
        return summary, content

    try:
        async with aclosing(guarded_stream(
            ctx, llm_stream, guards=guards, policy=ctx.policy,
            model=model, is_disconnected=request.is_disconnected, finalize=finalize,
        )) as stream:
            async for line in stream:
                yield line
    finally:
        ctx.usage = ctx.usage or {}
        ctx.usage.setdefault("latency_ms", round((time.perf_counter() - t_llm) * 1000))
        _record_total(ctx, t0)


def _blocked_response(
    ctx: GuardContext, decision: Decision, model: str, background: BackgroundTasks
) -> ChatResponse | JSONResponse:
    refusal = ChatResponse.refusal(ctx, model=model)
    refusal.x_guard.risk_level = "low"
    refusal.x_guard.pending_review = False
    if decision.guard != RATE_LIMIT_GUARD:
        return refusal
    retry_after = _retry_after(ctx)
    return JSONResponse(
        status_code=429,
        content=refusal.model_dump(mode="json"),
        headers={"X-Request-ID": ctx.request_id, "Retry-After": str(retry_after)},
        background=background,
    )


def _retry_after(ctx: GuardContext) -> int:
    for r in ctx.results:
        if r.guard == RATE_LIMIT_GUARD:
            for f in r.findings:
                value = f.get("retry_after")
                if isinstance(value, (int, float)) and value > 0:
                    return max(1, int(value))
    return 60


def _client_ip(request: Request) -> str | None:
    """`requests.client_ip` 是 inet 欄位；來源不是合法 IP（測試、Unix socket 等）時存 NULL。"""
    host = request.client.host if request.client else None
    if host is None:
        return None
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def _llm_kwargs(body: ChatRequest) -> dict[str, Any]:
    kwargs = {k: v for k in _PASSTHROUGH if (v := getattr(body, k)) is not None}
    kwargs.setdefault("temperature", settings.chat_temperature)
    kwargs["max_tokens"] = min(kwargs.get("max_tokens", settings.max_output_tokens),
                               settings.max_output_tokens)
    return kwargs


def _content(resp: Any) -> str:
    try:
        return str(resp.choices[0].message.content or "")
    except (AttributeError, IndexError, TypeError):
        return ""


def _usage(resp: Any) -> dict[str, int]:
    usage = getattr(resp, "usage", None)
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    return {k: v for k in keys if isinstance(v := getattr(usage, k, None), int)}


def _record_total(ctx: GuardContext, t0: float) -> None:
    ctx.usage = {**(ctx.usage or {}), "latency_total_ms": round((time.perf_counter() - t0) * 1000)}
