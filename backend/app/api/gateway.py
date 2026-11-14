"""OpenAI 相容 Gateway：`POST /v1/chat/completions`。

流程（docs/01 §2）：
驗證呼叫者 → 建立 GuardContext → ①②③ 輸入層 → 被擋則回安全拒答（不呼叫 LLM）
→ 呼叫 LLM → ⑥ 輸出層 → BackgroundTasks 非同步寫入稽核（ADR-5）。

- 被擋時回 HTTP 200 + `finish_reason="content_filter"`；限流（`input.rate_limit`）例外，
  回 429 + `Retry-After`，讓呼叫端可依標準方式退避。
- 每個回應都帶 `X-Request-ID`，可用來查詢事件細節。
- 串流（`stream=true`）：輸入層同上；通過後以 OpenAI chunk 格式回 SSE，輸出逐句檢查
  （`pipeline/stream_guard.py`），違規即中止並送 `content_filter` 拒答 chunk。
"""

from __future__ import annotations

import asyncio
import ipaddress
import time
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.core.config import settings
from app.core.deps import AuthenticatedCaller, Session, get_caller
from app.db.models import PolicyVersion, Tenant
from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.guards.prompt.template import strip_delimiter_echo
from app.guards.runtime.risk import RiskTracker
from app.pipeline.context import GuardContext, build_context
from app.pipeline.decision import Decision, aggregate
from app.pipeline.executor import Pipeline
from app.pipeline.stream_guard import guarded_stream, refusal_stream
from app.policy.defaults import get_default
from app.policy.engine import PolicyEngine
from app.policy.models import PolicySnapshot
from app.schemas.openai import ChatRequest, ChatResponse
from app.services import audit, llm_client

__all__ = ["router"]

router = APIRouter(prefix="/v1", tags=["gateway"])
Caller = Annotated[AuthenticatedCaller, Depends(get_caller)]
RATE_LIMIT_GUARD = "input.rate_limit"
_PASSTHROUGH = ("temperature", "max_tokens", "tools", "tool_choice")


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
        messages=[{"role": "user", "content": body.text}],
        original_text=body.text,
        llm_output=body.text if body.direction == "output" else None,
        policy=policy.snapshot,
    )
    guards: dict[Stage, list[BaseGuard]] = getattr(request.app.state, "guards", {})
    pipe = Pipeline(guards, policy)
    start = len(ctx.results)
    for stage in body.stages:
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

    def persist_later() -> None:
        background.add_task(
            audit.persist,
            ctx,
            model=model,
            api_key_id=caller.api_key_id,
            client_ip=_client_ip(request),
        )
        if (tracker := _risk_tracker(request)) is not None:
            background.add_task(tracker.record, ctx)

    decision = await pipe.run_input(ctx)
    if decision.blocked:
        _record_total(ctx, t0)
        persist_later()
        if body.stream and decision.guard != RATE_LIMIT_GUARD:
            return StreamingResponse(refusal_stream(ctx, model), media_type=_SSE,
                                     headers={"X-Request-ID": ctx.request_id},
                                     background=background)
        return _blocked_response(ctx, decision, model, background)

    t_llm = time.perf_counter()
    try:
        kwargs = _llm_kwargs(body)
        if body.stream:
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
    if body.stream:
        return StreamingResponse(
            _stream_body(ctx, resp, request, guards, model, t0, t_llm,
                         caller.api_key_id),
            media_type=_SSE, headers={"X-Request-ID": ctx.request_id})
    ctx.llm_output = strip_delimiter_echo(_content(resp))
    ctx.usage = {**_usage(resp), "latency_ms": round((time.perf_counter() - t_llm) * 1000)}

    out = await pipe.run_output(ctx)
    _record_total(ctx, t0)
    persist_later()
    if out.blocked:
        return _blocked_response(ctx, out, model, background)
    return ChatResponse.from_ctx(ctx, model=model)


_SSE = "text/event-stream"
_PENDING_AUDITS: set[asyncio.Task[Any]] = set()


async def _stream_body(
    ctx: GuardContext, llm_stream: Any, request: Request,
    guards: dict[Stage, list[BaseGuard]], model: str, t0: float, t_llm: float,
    api_key_id: str | None,
) -> Any:
    """串流回應本體；結束、中止或客戶端斷線時都寫入稽核。"""
    try:
        async for line in guarded_stream(ctx, llm_stream, guards=guards, policy=ctx.policy,
                                         model=model, is_disconnected=request.is_disconnected):
            yield line
    finally:
        ctx.usage = {**(ctx.usage or {}),
                     "latency_ms": round((time.perf_counter() - t_llm) * 1000)}
        _record_total(ctx, t0)
        # 斷線時 generator 會被取消，另開 task 才不會連稽核一起被取消
        jobs: list[Coroutine[Any, Any, Any]] = [
            audit.persist(ctx, model=model, api_key_id=api_key_id, client_ip=_client_ip(request))
        ]
        if (tracker := _risk_tracker(request)) is not None:
            jobs.append(tracker.record(ctx))
        for job in jobs:
            task = asyncio.create_task(job)
            _PENDING_AUDITS.add(task)
            task.add_done_callback(_PENDING_AUDITS.discard)


def _blocked_response(
    ctx: GuardContext, decision: Decision, model: str, background: BackgroundTasks
) -> ChatResponse | JSONResponse:
    refusal = ChatResponse.refusal(ctx, model=model)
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
