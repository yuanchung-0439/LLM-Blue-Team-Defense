"""OpenAI 相容 Gateway：`POST /v1/chat/completions`。

流程（docs/01 §2）：
驗證呼叫者 → 建立 GuardContext → ①②③ 輸入層 → 被擋則回安全拒答（不呼叫 LLM）
→ 呼叫 LLM → ⑥ 輸出層 → BackgroundTasks 非同步寫入稽核（ADR-5）。

- 被擋時回 HTTP 200 + `finish_reason="content_filter"`；限流（`input.rate_limit`）例外，
  回 429 + `Retry-After`，讓呼叫端可依標準方式退避。
- 每個回應都帶 `X-Request-ID`，可用來查詢事件細節。
- 串流（`stream=true`）尚未支援，目前回 400。
"""

from __future__ import annotations

import ipaddress
import time
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app.core.deps import AuthenticatedCaller, get_caller
from app.guards.base import BaseGuard, Stage
from app.pipeline.context import GuardContext, build_context
from app.pipeline.decision import Decision
from app.pipeline.executor import Pipeline
from app.schemas.openai import ChatRequest, ChatResponse
from app.services import audit, llm_client

__all__ = ["router"]

router = APIRouter(prefix="/v1", tags=["gateway"])
Caller = Annotated[AuthenticatedCaller, Depends(get_caller)]
RATE_LIMIT_GUARD = "input.rate_limit"
_PASSTHROUGH = ("temperature", "max_tokens", "tools", "tool_choice")


@router.post("/chat/completions", response_model=ChatResponse)
async def chat_completions(
    body: ChatRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    caller: Caller,
) -> ChatResponse | JSONResponse:
    if body.stream:
        raise HTTPException(status_code=400, detail="串流尚未支援，請改用 stream=false")

    t0 = time.perf_counter()
    ctx = await build_context(body, caller)
    response.headers["X-Request-ID"] = ctx.request_id
    guards: dict[Stage, list[BaseGuard]] = getattr(request.app.state, "guards", {})
    pipe = Pipeline(guards, ctx.policy)

    def persist_later() -> None:
        background.add_task(
            audit.persist,
            ctx,
            model=body.model,
            api_key_id=caller.api_key_id,
            client_ip=_client_ip(request),
        )

    decision = await pipe.run_input(ctx)
    if decision.blocked:
        _record_total(ctx, t0)
        persist_later()
        return _blocked_response(ctx, decision, body.model, background)

    t_llm = time.perf_counter()
    try:
        resp = await llm_client.chat(body.model, ctx.final_messages(), **_llm_kwargs(body))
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
    ctx.llm_output = _content(resp)
    ctx.usage = {**_usage(resp), "latency_ms": round((time.perf_counter() - t_llm) * 1000)}

    out = await pipe.run_output(ctx)
    _record_total(ctx, t0)
    persist_later()
    if out.blocked:
        return _blocked_response(ctx, out, body.model, background)
    return ChatResponse.from_ctx(ctx, model=body.model)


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
    return {k: v for k in _PASSTHROUGH if (v := getattr(body, k)) is not None}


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
