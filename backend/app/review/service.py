"""建立、沿用與決定人工審查任務。"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import unicodedata
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Float, Select, false, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.deps import AuthenticatedCaller
from app.db.models import Request, ReviewTask, User
from app.db.models.review import ReviewVector
from app.flywheel.service import add_review_candidate
from app.guards.base import Action, BaseGuard
from app.pipeline.context import GuardContext
from app.policy.models import ReviewMode, ReviewPolicy
from app.review.risk import RiskAssessment
from app.schemas.openai import REFUSAL
from app.schemas.review import ResolvedStatus, ReviewDecision, ReviewTaskResponse, UserReview
from app.services import llm_client, pubsub
from app.services.audit_log import write_audit_log
from app.services.redaction import redact_for_storage

logger = logging.getLogger(__name__)
REVIEW_STREAM_TIMEOUT = 600
_DECIDED = ("approved", "edited", "rejected")
_STATUS: dict[str, ResolvedStatus] = {
    "approve": "approved", "edit": "edited", "reject": "rejected",
}


def task_response(
    task: ReviewTask, username: str | None, reviewer: str | None,
) -> ReviewTaskResponse:
    return ReviewTaskResponse.model_validate(
        {**vars(task), "username": username, "reviewer": reviewer},
    )


def task_query() -> Select[ReviewTask, str, str]:
    owner, reviewer = aliased(User), aliased(User)
    return (
        select(ReviewTask, owner.username, reviewer.username)
        .outerjoin(owner, ReviewTask.user_id == owner.id)
        .outerjoin(reviewer, ReviewTask.reviewer_id == reviewer.id)
    )


async def get_task(session: AsyncSession, tenant_id: UUID, task_id: UUID) -> ReviewTaskResponse:
    row = (await session.execute(
        task_query().where(ReviewTask.tenant_id == tenant_id, ReviewTask.id == task_id),
    )).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="找不到審查任務")
    return task_response(*row)


async def get_user_review(
    session: AsyncSession, caller: AuthenticatedCaller, task_id: UUID,
) -> UserReview:
    owner = ReviewTask.user_id == UUID(caller.user_id)
    if caller.api_key_id is not None and caller.user_id == caller.api_key_id:
        owner = ReviewTask.user_id.is_(None) & (Request.api_key_id == UUID(caller.api_key_id))
    task = await session.scalar(
        select(ReviewTask).join(Request, ReviewTask.request_id == Request.id).where(
            ReviewTask.id == task_id, ReviewTask.tenant_id == UUID(caller.tenant_id), owner,
        ),
    )
    if task is None:
        raise HTTPException(status_code=404, detail="找不到審查任務")
    return UserReview.model_validate(task, from_attributes=True)


async def embed_question(question: str) -> list[float] | None:
    try:
        vector = await llm_client.embed(question)
        if len(vector) == 1024 and all(math.isfinite(value) for value in vector) and any(vector):
            return vector
    except Exception:
        logger.warning("審查問題向量化失敗，僅比對問題雜湊")
    return None


async def create_task(
    session: AsyncSession,
    ctx: GuardContext,
    request: Request,
    risk: RiskAssessment,
    mode: ReviewMode,
    cfg: ReviewPolicy,
    *,
    allow_reuse: bool = True,
) -> tuple[ReviewTaskResponse, bool]:
    user_message = request.input_redacted or ""
    question = " ".join(unicodedata.normalize("NFKC", user_message).split())
    # 正規化可能讓全形個資變成可辨識格式，向量化前再遮罩一次。
    question = (await redact_for_storage(question) or "").casefold()
    question_hash = hashlib.sha256(question.encode("utf-8")).hexdigest()
    previous = None
    embedding = None
    if request.user_id is not None:
        owner = ReviewTask.user_id == request.user_id
    elif request.api_key_id is not None:
        owner = ReviewTask.user_id.is_(None) & (Request.api_key_id == request.api_key_id)
    else:
        owner = false()
    decided = select(ReviewTask).join(Request, ReviewTask.request_id == Request.id).where(
        ReviewTask.tenant_id == request.tenant_id,
        ReviewTask.policy_version_id == request.policy_version_id,
        ReviewTask.status.in_(_DECIDED),
        ReviewTask.final_reply.is_not(None),
        or_(ReviewTask.status == "rejected", owner),
    )
    can_reuse = allow_reuse and request.policy_version_id is not None
    if cfg.reuse.enabled:
        if can_reuse:
            previous = await session.scalar(
                decided.where(ReviewTask.question_hash == question_hash)
                .order_by(ReviewTask.decided_at.desc(), ReviewTask.id).limit(1),
            )
        if previous is None and question:
            embedding = await embed_question(question)
            if can_reuse and embedding is not None:
                distance = ReviewTask.embedding.op("<=>", return_type=Float())(
                    literal(embedding, type_=ReviewVector()),
                )
                previous = await session.scalar(
                    decided.where(
                        ReviewTask.embedding.is_not(None), distance <= 1 - cfg.reuse.similarity,
                    )
                    .order_by(distance).limit(1),
                )
    triggered = [{"guard": result.guard, "action": result.action.value}
                 for result in ctx.results if result.action is not Action.ALLOW]
    reasons = [await redact_for_storage(reason) or "" for reason in risk.reasons]

    # 先寫入外鍵需要的請求列，完整 Guard 稽核由閘道背景補上。
    session.add(request)
    await session.flush()
    reused_rejection = previous is not None and previous.status == "rejected"
    final_reply = previous.final_reply if previous is not None else None
    task = ReviewTask(
        request_id=request.id, tenant_id=request.tenant_id, user_id=request.user_id,
        policy_version_id=request.policy_version_id,
        risk_level=risk.level, mode=mode, status="reused" if previous else "pending",
        reasons=reasons, triggered=triggered, user_message=user_message,
        draft_reply=request.output_redacted, suggested_action=risk.suggested_action,
        final_reply=REFUSAL if reused_rejection else final_reply,
        reused_from=previous.id if previous else None, question_hash=question_hash,
        embedding=embedding, decided_at=datetime.now(UTC) if previous else None,
    )
    session.add(task)
    await session.flush()
    response = await get_task(session, task.tenant_id, task.id)
    await session.commit()
    await _publish("review_created", response)
    return response, reused_rejection


async def decide(
    session: AsyncSession,
    actor: User,
    task_id: UUID,
    body: ReviewDecision,
    *,
    output_pii: BaseGuard | None,
    pii_config: dict[str, object],
) -> ReviewTaskResponse:
    task = await session.scalar(
        select(ReviewTask).where(
            ReviewTask.tenant_id == actor.tenant_id, ReviewTask.id == task_id,
        ).with_for_update(),
    )
    if task is None:
        raise HTTPException(status_code=404, detail="找不到審查任務")
    if task.status != "pending":
        raise HTTPException(status_code=409, detail="審查任務已完成")

    if body.action == "edit":
        reply = body.reply
        if output_pii is not None:
            ctx = GuardContext(
                request_id=task.request_id, tenant_id=str(task.tenant_id),
                user_id=str(task.user_id or ""), original_text="", messages=[], llm_output=reply,
            )
            result = await output_pii.check(
                ctx, {**pii_config, "block_entities": [], "action": "sanitize"},
            )
            if result.action is Action.BLOCK:
                raise HTTPException(status_code=422, detail="修訂回覆未通過個資檢查")
            if result.modified_text is not None:
                reply = result.modified_text
        task.final_reply = await redact_for_storage(reply)
    elif body.action == "reject":
        task.final_reply = REFUSAL
    else:
        task.final_reply = task.draft_reply

    task.status = _STATUS[body.action]
    task.comment = await redact_for_storage(body.comment)
    task.decided_at = datetime.now(UTC)
    task.reviewer_id = actor.id
    await write_audit_log(
        session, actor_id=actor.id, action="review.decide", target_type="review_task",
        target_id=task.id, before={"status": "pending"},
        after={"status": task.status, "final_reply": task.final_reply, "comment": task.comment},
    )
    await add_review_candidate(session, task, actor)
    response = await get_task(session, task.tenant_id, task.id)
    await session.commit()
    await _publish("review_decided", response)
    return response


async def _publish(
    event: Literal["review_created", "review_decided"], response: ReviewTaskResponse,
) -> None:
    message = json.dumps(
        {"event": event, "data": response.model_dump(mode="json")}, ensure_ascii=False,
    )
    await pubsub.publish_review(response.tenant_id, response.id, message)
