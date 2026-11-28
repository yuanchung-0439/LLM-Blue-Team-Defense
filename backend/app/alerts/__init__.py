"""在背景傳送安全事件摘要。"""

import asyncio
import hmac
import json
import logging
import re
from collections.abc import Sequence
from urllib.parse import quote

import httpx
from redis.asyncio import Redis

from app.core.config import settings
from app.guards.base import Action, GuardResult

logger = logging.getLogger(__name__)
_SEVERITY = {"low": 0, "medium": 1, "high": 2, "critical": 3}
_TASKS: set[asyncio.Task[None]] = set()
_REASONS = frozenset({
    "canary_leak", "system_prompt_similarity", "risk_elevated", "retrieval_injection",
    "citation_unknown", "pg2_block", "suspicious", "judge_parse_error", "judge_uncertain",
    "judge:injection", "judge:jailbreak", "judge:leak", "judge:pii", "judge:tool_abuse",
    "judge:none",
    "tool_not_allowed", "tool_permission_denied", "tool_args_invalid", "tool_args_pii",
    "tool_args_pii_unavailable", "tool_external_domain", "tool_duplicate", "tool_repeat_limit",
    "tool_repeat_unavailable", "tool_guard_error", "tool_timeout", "tool_execution_error",
})
_LIMIT_REASONS = frozenset({
    "characters", "tokens", "messages", "requests_per_minute", "daily_tokens",
})
_PREFIXES = _LIMIT_REASONS | {"rule", "keyword", "secret", "unsafe", "guard_error"}
_PII_LOCATION = re.compile(r"[A-Z_]+@\d+-\d+")


def schedule_alert(
    tenant_id: str,
    request_id: str,
    severity: str,
    primary: GuardResult,
    *,
    results: Sequence[GuardResult] = (),
) -> None:
    """達門檻時排入背景傳送，只從 Guard 結果挑選固定診斷代碼。"""
    webhook_url = settings.alert_webhook_url
    if not webhook_url or (
        primary.action is not Action.BLOCK
        and _SEVERITY.get(severity, -1) < _SEVERITY[settings.alert_min_severity]
    ):
        return

    triggered = [primary, *(
        result for result in results
        if result is not primary and result.action in (Action.BLOCK, Action.FLAG)
    )]
    guards = list(dict.fromkeys(result.guard for result in triggered))
    reasons = list(dict.fromkeys(
        code for result in triggered for reason in result.reasons if (code := _reason_code(reason))
    ))
    main_reason = primary.reasons[0].split("@", 1)[0] if primary.reasons else ""
    reason_prefix = main_reason.partition(":")[0]
    if reason_prefix in _LIMIT_REASONS:
        main_reason = reason_prefix
    fingerprint = hmac.digest(
        settings.pii_salt.encode(), json.dumps([tenant_id, primary.guard, main_reason]).encode(),
        "sha256",
    ).hex()
    base_url = settings.alert_public_base_url.rstrip("/")
    event_url = f"{base_url}/events/{quote(request_id, safe='')}"
    payload = {
        "content": f"安全告警：{primary.action.value} / {severity} · {primary.guard} · {event_url}",
        "request_id": request_id,
        "decision": primary.action.value,
        "severity": severity,
        "guards": guards,
        "reasons": reasons,
        "event_url": event_url,
    }
    task = asyncio.create_task(_deliver(webhook_url, fingerprint, request_id, payload))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _reason_code(reason: str) -> str | None:
    if reason in _REASONS:
        return reason
    if _PII_LOCATION.fullmatch(reason):
        return "pii_detected"
    prefix = reason.partition(":")[0]
    return prefix if prefix in _PREFIXES else None


async def _claim(fingerprint: str) -> bool:
    async with asyncio.timeout(1.0), Redis.from_url(settings.redis_url) as redis:
        return bool(await redis.set(f"alerts:{fingerprint}", "1", nx=True, ex=60))


async def _deliver(
    webhook_url: str, fingerprint: str, request_id: str, payload: dict[str, str | list[str]],
) -> None:
    try:
        if not await _claim(fingerprint):
            return
    except Exception as error:
        logger.warning("告警去重失敗，繼續傳送：%s（%s）", request_id, type(error).__name__)

    try:
        async with asyncio.timeout(3.0), httpx.AsyncClient(timeout=3.0) as client:
            response = await client.post(webhook_url, json=payload)
            response.raise_for_status()
    except Exception as error:
        logger.warning("告警 webhook 傳送失敗：%s（%s）", request_id, type(error).__name__)
