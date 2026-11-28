"""將單次 GuardContext 批次持久化為請求、結果與安全事件。"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from decimal import Decimal
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts import schedule_alert
from app.core.config import settings
from app.db.models import GuardResult as GuardResultRow
from app.db.models import Request, SecurityEvent
from app.db.session import async_session_factory
from app.guards.base import Action, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.services.redaction import redact_for_storage

logger = logging.getLogger(__name__)
EVENTS_CHANNEL = "events:new"


async def persist(
    ctx: GuardContext,
    *,
    session: AsyncSession | None = None,
    source: str = "api",
    model: str | None = None,
    api_key_id: str | None = None,
    client_ip: str | None = None,
    upsert_request: bool = False,
) -> None:
    """一次 commit 寫入 request、guard_results 與必要的 security_event。"""
    if session is not None:
        await _persist_rows(ctx, session, source, model, api_key_id, client_ip, upsert_request)
        return
    async with async_session_factory() as owned_session:
        await _persist_rows(
            ctx, owned_session, source, model, api_key_id, client_ip, upsert_request,
        )


async def request_record(
    ctx: GuardContext,
    *,
    source: str = "api",
    model: str | None = None,
    api_key_id: str | None = None,
    client_ip: str | None = None,
) -> Request:
    """建立已遮罩的請求列，可先與審查任務一起提交。"""
    worst = _worst_result(ctx.results)
    usage = ctx.usage or {}
    model_name = model or settings.default_model
    guard_latency = round(sum(r.latency_ms for r in ctx.results))
    llm_latency = _integer(usage.get("latency_ms")) or 0
    total_latency = _integer(usage.get("latency_total_ms"))
    if total_latency is None:
        total_latency = guard_latency + llm_latency
    return Request(
        id=ctx.request_id,
        tenant_id=UUID(ctx.tenant_id),
        user_id=_uuid_or_none(ctx.user_id) if ctx.user_id != api_key_id else None,
        api_key_id=_uuid_or_none(api_key_id),
        session_id=await redact_for_storage(ctx.session_id),
        source=source,
        model=model_name,
        policy_version_id=_policy_version_id(ctx.policy),
        input_redacted=await redact_for_storage(ctx.content_text),
        input_hash=hashlib.sha256(ctx.original_text.encode("utf-8")).hexdigest(),
        output_redacted=await redact_for_storage(ctx.llm_output),
        decision=(worst.action if worst else Action.ALLOW).value,
        blocked_stage=(worst.stage.value if worst and worst.action is Action.BLOCK else None),
        attack_category=await _category(worst),
        risk_score=max((r.score for r in ctx.results if r.score is not None), default=None),
        prompt_tokens=_integer(usage.get("prompt_tokens")),
        completion_tokens=_integer(usage.get("completion_tokens")),
        cost_usd=_request_cost(model_name, usage),
        latency_guard_ms=guard_latency,
        latency_llm_ms=llm_latency,
        latency_total_ms=total_latency,
        client_ip=client_ip,
    )


async def _persist_rows(
    ctx: GuardContext,
    session: AsyncSession,
    source: str,
    model: str | None,
    api_key_id: str | None,
    client_ip: str | None,
    upsert_request: bool,
) -> None:
    worst = _worst_result(ctx.results)
    request = await request_record(
        ctx, source=source, model=model, api_key_id=api_key_id, client_ip=client_ip,
    )
    category = request.attack_category
    severity = "high" if worst and worst.action is Action.BLOCK else "medium"
    rows: list[Any] = []
    if (ctx.usage or {}).get("stream_incomplete"):
        rows.append(await _guard_row(ctx.request_id, GuardResult(
            guard="runtime.stream", stage=Stage.RUNTIME, action=Action.ALLOW,
            reasons=["stream_incomplete"],
        ), len(ctx.results)))
    for index, result in enumerate(ctx.results):
        rows.append(await _guard_row(ctx.request_id, result, index))
    if worst is not None and worst.action in {Action.BLOCK, Action.FLAG}:
        rows.append(
            SecurityEvent(
                request_id=ctx.request_id,
                severity=severity,
                category=category or worst.guard,
                summary=f"{worst.guard} 判定為 {worst.action.value}",
            )
        )
    # models 之間沒有 relationship，unit of work 不保證插入順序：先 flush request 以滿足
    # guard_results / security_events 的外鍵，仍在同一個交易內一次 commit。
    if upsert_request:
        values = {name: value for name, value in vars(request).items() if not name.startswith("_")}
        statement = insert(Request).values(**values)
        await session.execute(statement.on_conflict_do_update(
            index_elements=[Request.id],
            set_={name: statement.excluded[name] for name in values if name != "id"},
        ))
    else:
        session.add(request)
    await session.flush()
    session.add_all(rows)
    await session.commit()
    if worst is not None and worst.action in {Action.BLOCK, Action.FLAG}:
        payload = {
            "request_id": ctx.request_id,
            "tenant_id": ctx.tenant_id,
            "decision": worst.action.value,
            "stage": worst.stage.value,
            "guard": worst.guard,
            "category": category or worst.guard,
            "severity": severity,
        }
        try:
            await _publish_event(payload)
        except Exception:
            logger.warning("即時安全事件發布失敗：%s", ctx.request_id, exc_info=True)
        schedule_alert(ctx.tenant_id, ctx.request_id, severity, worst, results=ctx.results)


async def _publish_event(payload: Mapping[str, object]) -> None:
    """將已提交的 BLOCK / FLAG 摘要發布到 Redis。"""
    client = Redis.from_url(settings.redis_url)
    try:
        await client.publish(EVENTS_CHANNEL, json.dumps(payload, ensure_ascii=False))
    finally:
        await client.aclose()


async def _redact_finding(value: Any) -> Any:
    if isinstance(value, str):
        return await redact_for_storage(value)
    if isinstance(value, dict):
        return {key: await _redact_finding(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [await _redact_finding(item) for item in value]
    return value


async def _guard_row(request_id: str, result: GuardResult, index: int) -> GuardResultRow:
    direction = (
        result.stage.value
        if result.stage in (Stage.OUTPUT, Stage.MEMORY, Stage.RETRIEVAL) else "input"
    )
    reasons = [await redact_for_storage(reason) or "" for reason in result.reasons]
    error = next(
        (r.removeprefix("guard_error:") for r in reasons if r.startswith("guard_error:")),
        None,
    )
    return GuardResultRow(
        request_id=request_id,
        stage=result.stage.value,
        guard=result.guard,
        direction=direction,
        action=result.action.value,
        score=result.score,
        reasons=reasons,
        findings=[await _redact_finding(finding) for finding in result.findings],
        latency_ms=result.latency_ms,
        error=error,
        seq=result.seq if result.seq is not None else index,
    )


def _worst_result(results: list[GuardResult]) -> GuardResult | None:
    return max(results, key=lambda result: result.action.severity, default=None)


async def _category(result: GuardResult | None) -> str | None:
    if result is None:
        return None
    if result.reasons:
        reason = await redact_for_storage(result.reasons[0])
        if reason:
            return reason.split("@", 1)[0]
    return result.guard


def _policy_version_id(policy: Any) -> UUID | None:
    value = policy.get("id") if isinstance(policy, dict) else getattr(policy, "id", None)
    return _uuid_or_none(value)


def _uuid_or_none(value: object) -> UUID | None:
    try:
        return UUID(str(value)) if value is not None else None
    except ValueError:
        return None


def _integer(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, (int, float, str)) and not isinstance(value, bool):
        try:
            return Decimal(str(value))
        except ArithmeticError:
            return None
    return None


def _request_cost(model: str, usage: Mapping[str, object]) -> Decimal | None:
    """本地模型成本固定為 0；遠端模型沿用 LiteLLM 提供的成本。"""
    if model.startswith(("ollama/", "ollama_chat/", "local/")):
        return Decimal("0")
    return _decimal(usage.get("cost_usd"))
