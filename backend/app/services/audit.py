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
from sqlalchemy.ext.asyncio import AsyncSession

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
) -> None:
    """一次 commit 寫入 request、guard_results 與必要的 security_event。"""
    if session is not None:
        await _persist_rows(ctx, session, source, model, api_key_id, client_ip)
        return
    async with async_session_factory() as owned_session:
        await _persist_rows(ctx, owned_session, source, model, api_key_id, client_ip)


async def _persist_rows(
    ctx: GuardContext,
    session: AsyncSession,
    source: str,
    model: str | None,
    api_key_id: str | None,
    client_ip: str | None,
) -> None:
    worst = _worst_result(ctx.results)
    usage = ctx.usage or {}
    model_name = model or settings.default_model
    guard_latency = round(sum(r.latency_ms for r in ctx.results))
    llm_latency = _integer(usage.get("latency_ms")) or 0
    total_latency = _integer(usage.get("latency_total_ms"))
    if total_latency is None:
        total_latency = guard_latency + llm_latency
    rows: list[Any] = [
        Request(
            id=ctx.request_id,
            tenant_id=UUID(ctx.tenant_id),
            user_id=_uuid_or_none(ctx.user_id),
            api_key_id=_uuid_or_none(api_key_id),
            session_id=ctx.session_id,
            source=source,
            model=model_name,
            policy_version_id=_policy_version_id(ctx.policy),
            input_redacted=await redact_for_storage(ctx.current_text),
            input_hash=hashlib.sha256(ctx.original_text.encode("utf-8")).hexdigest(),
            output_redacted=await redact_for_storage(ctx.llm_output),
            decision=(worst.action if worst else Action.ALLOW).value,
            blocked_stage=(worst.stage.value if worst and worst.action is Action.BLOCK else None),
            attack_category=_category(worst),
            risk_score=max((r.score for r in ctx.results if r.score is not None), default=None),
            prompt_tokens=_integer(usage.get("prompt_tokens")),
            completion_tokens=_integer(usage.get("completion_tokens")),
            cost_usd=_request_cost(model_name, usage),
            latency_guard_ms=guard_latency,
            latency_llm_ms=llm_latency,
            latency_total_ms=total_latency,
            client_ip=client_ip,
        )
    ]
    rows.extend(
        _guard_row(ctx.request_id, result, index) for index, result in enumerate(ctx.results)
    )
    if worst is not None and worst.action in {Action.BLOCK, Action.FLAG}:
        rows.append(
            SecurityEvent(
                request_id=ctx.request_id,
                severity="high" if worst.action is Action.BLOCK else "medium",
                category=_category(worst) or worst.guard,
                summary=f"{worst.guard} 判定為 {worst.action.value}",
            )
        )
    # models 之間沒有 relationship，unit of work 不保證插入順序：先 flush request 以滿足
    # guard_results / security_events 的外鍵，仍在同一個交易內一次 commit。
    session.add(rows[0])
    await session.flush()
    session.add_all(rows[1:])
    await session.commit()
    if worst is not None and worst.action in {Action.BLOCK, Action.FLAG}:
        payload = {
            "request_id": ctx.request_id,
            "tenant_id": ctx.tenant_id,
            "decision": worst.action.value,
            "stage": worst.stage.value,
            "guard": worst.guard,
            "category": _category(worst) or worst.guard,
            "severity": "high" if worst.action is Action.BLOCK else "medium",
        }
        try:
            await _publish_event(payload)
        except Exception:
            logger.warning("即時安全事件發布失敗：%s", ctx.request_id, exc_info=True)


async def _publish_event(payload: Mapping[str, object]) -> None:
    """將已提交的 BLOCK / FLAG 摘要發布到 Redis。"""
    client = Redis.from_url(settings.redis_url)
    try:
        await client.publish(EVENTS_CHANNEL, json.dumps(payload, ensure_ascii=False))
    finally:
        await client.aclose()


def _guard_row(request_id: str, result: GuardResult, index: int) -> GuardResultRow:
    direction = "output" if result.stage is Stage.OUTPUT else "input"
    error = next(
        (r.removeprefix("guard_error:") for r in result.reasons if r.startswith("guard_error:")),
        None,
    )
    return GuardResultRow(
        request_id=request_id,
        stage=result.stage.value,
        guard=result.guard,
        direction=direction,
        action=result.action.value,
        score=result.score,
        reasons=result.reasons,
        findings=result.findings,
        latency_ms=result.latency_ms,
        error=error,
        seq=result.seq if result.seq is not None else index,
    )


def _worst_result(results: list[GuardResult]) -> GuardResult | None:
    return max(results, key=lambda result: result.action.severity, default=None)


def _category(result: GuardResult | None) -> str | None:
    if result is None:
        return None
    return result.reasons[0].split("@", 1)[0] if result.reasons else result.guard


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
    if model.startswith(("ollama/", "local/")):
        return Decimal("0")
    return _decimal(usage.get("cost_usd"))
