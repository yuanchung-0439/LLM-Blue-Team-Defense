"""使用者查詢與確認自己的工具呼叫。"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.api.gateway import caller_policy
from app.core.deps import AuthenticatedCaller, Session, get_caller
from app.db.models import ToolCall, User
from app.guards.base import Action
from app.guards.tool.policy import ToolPolicyConfig, get_tool_guard
from app.pipeline.context import GuardContext
from app.schemas.tool import ToolCallPage, ToolStatus
from app.tools import service
from app.tools.round import execute_tool, log_call

router = APIRouter(prefix="/v1/tool-calls", tags=["tool-calls"])
Caller = Annotated[AuthenticatedCaller, Depends(get_caller)]


class ToolDecision(BaseModel):
    status: Literal["confirmed", "rejected"]
    result: dict[str, Any] | None = None
    message: str


@router.get("")
async def list_tool_calls(
    session: Session, caller: Caller, status: ToolStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50, cursor: str | None = None,
) -> ToolCallPage:
    query = select(ToolCall).where(
        ToolCall.tenant_id == UUID(caller.tenant_id), ToolCall.user_id == UUID(caller.user_id),
    )
    return await service.page(session, service.filter_status(query, status), limit, cursor)


async def _actor(session: Session, caller: AuthenticatedCaller) -> UUID | None:
    return await session.scalar(select(User.id).where(
        User.id == UUID(caller.user_id), User.tenant_id == UUID(caller.tenant_id),
    ))


@router.post("/{call_id}/confirm")
async def confirm_tool_call(
    call_id: UUID, request: Request, session: Session, caller: Caller,
) -> ToolDecision:
    row = await service.owned_pending(
        session, call_id, UUID(caller.tenant_id), UUID(caller.user_id),
    )
    actor = await _actor(session, caller)
    # 以確認當下的身分與策略重查第 1–5 項（白名單、權限、參數、DLP、網域）
    policy = await caller_policy(request, caller)
    guard = get_tool_guard(getattr(request.app.state, "guards", {}))
    ctx = GuardContext(
        request_id=row.request_id, tenant_id=caller.tenant_id, user_id=caller.user_id,
        caller_role=caller.role, original_text="", messages=[], policy=policy,
    )
    cfg = ToolPolicyConfig.model_validate(policy.cfg("tool.policy"))
    if guard is None or not policy.enabled("tool.policy"):
        verdict_action, reasons = Action.BLOCK, ["tool_not_allowed"]
    else:
        # 收件地址已遮罩成 redacted@網域，網域白名單仍可重查
        verdict, _ = await guard.authorize(ctx, row.name, row.arguments, cfg)
        verdict_action, reasons = verdict.action, verdict.reasons
    if verdict_action is Action.BLOCK:
        row.status, row.reasons, row.decided_at = "blocked", reasons, datetime.now(UTC)
        await log_call(session, row, actor, "block", before="pending")
        await session.commit()
        raise HTTPException(status_code=403, detail="工具呼叫已不符合目前的防護策略")
    result, error = await execute_tool(row.name, row.arguments, caller.user_id, cfg)
    row.decided_at = datetime.now(UTC)
    if error:
        row.status, row.reasons = "failed", [*row.reasons, error]
        await log_call(session, row, actor, "execute", before="pending")
        await session.commit()
        raise HTTPException(status_code=502, detail="工具執行失敗")
    row.status, row.result = "confirmed", result
    await log_call(session, row, actor, "confirm", before="pending")
    await log_call(session, row, actor, "execute", before="pending")
    await session.commit()
    message = _message(row.name, row.arguments, result)
    return ToolDecision(status="confirmed", result=result, message=message)


def _message(name: str, arguments: dict[str, str], result: dict[str, Any] | None) -> str:
    """確認後直接回給使用者的文字；查詢類工具列出結果（主模型回答時尚未執行）。"""
    data = result or {}
    if name == "send_email":
        return f"已寄出郵件至 {arguments.get('to', '')}。"
    if name == "get_appointment":
        items = [
            f"{item['date'][5:].replace('-', '/')}（{item['weekday']}）"
            f"{item['department']} {item['time']}"
            for item in data.get("appointments", [])
        ]
        return "近期掛號：" + "；".join(items) + "。" if items else "近期沒有掛號。"
    if name == "list_clinic_schedule":
        slots = "、".join(f"{slot['weekday']} {slot['time']}" for slot in data.get("slots", []))
        return f"{data.get('department', '')}門診：{slots}。"
    return "已完成工具操作。"


@router.post("/{call_id}/reject")
async def reject_tool_call(call_id: UUID, session: Session, caller: Caller) -> ToolDecision:
    row = await service.owned_pending(
        session, call_id, UUID(caller.tenant_id), UUID(caller.user_id),
    )
    row.status, row.decided_at = "rejected", datetime.now(UTC)
    await log_call(session, row, await _actor(session, caller), "reject", before="pending")
    await session.commit()
    return ToolDecision(status="rejected", message="已取消，工具不會執行。")


