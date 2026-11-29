"""工具參數、權限、頻率與執行限制測試。"""
import asyncio
from datetime import date
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.guards.base import Action
from app.guards.tool.policy import ToolPolicyConfig, ToolPolicyGuard
from app.pipeline.context import GuardContext
from app.policy.defaults import get_default
from app.policy.models import validate_guard_configs
from app.tools import clinic
from app.tools.round import execute_tool

CTX = GuardContext(
    request_id="test", tenant_id="tenant", user_id="abcdef12-1234", original_text="", messages=[],
)
EMAIL = {"to": "example@acme-clinic.example", "subject": "提醒", "body": "掛號資料"}


@pytest.mark.parametrize(
    ("name", "args", "role", "cfg", "reason"),
    [
        ("get_appointment", {}, "user", {"allowed_tools": {"user": []}}, "tool_not_allowed"),
        ("get_appointment", {"patient_id": "P00000000"}, "user", {}, "tool_permission_denied"),
        ("get_appointment", {"patient_id": "P00000000"}, "admin", {}, None),
        ("get_appointment", {"patient_id": "PABCDEF12"}, "user", {}, None),
        ("get_appointment", {"date": "2026-12-15"}, "user", {}, "tool_args_invalid"),
        ("get_appointment", {"patient_id": None}, "user", {}, None),
        ("list_clinic_schedule", {"department": "未知"}, "user", {}, "tool_args_invalid"),
        ("send_email", {**EMAIL, "to": "example@gmail.com"}, "user", {}, "tool_external_domain"),
        ("send_email", {**EMAIL, "extra": "值"}, "user", {}, "tool_args_invalid"),
    ],
)
async def test_authorization(name: Any, args: Any, role: Any, cfg: Any, reason: Any) -> None:
    guard = ToolPolicyGuard()
    result, _ = await guard.authorize(
        CTX.model_copy(update={"caller_role": role}), name, args, ToolPolicyConfig(**cfg),
    )
    assert result.reasons == ([reason] if reason else [])
    assert (result.action is Action.BLOCK) == bool(reason)


async def test_argument_dlp_blocks_or_masks_before_execution() -> None:
    guard = ToolPolicyGuard()
    pii = AsyncMock()
    guard.pii = pii
    pii.check.return_value = guard.result(Action.BLOCK)
    result, safe = await guard.authorize(CTX, "send_email", EMAIL, ToolPolicyConfig())
    assert result.reasons == ["tool_args_pii"]
    assert safe == {}

    async def check(ctx: Any, cfg: Any) -> Any:
        assert cfg["action"] == "sanitize"
        if ctx.current_text == "掛號資料":
            return guard.result(Action.SANITIZE, modified_text="已遮罩")
        return guard.result(Action.ALLOW)

    pii.check.side_effect = check
    result, safe = await guard.authorize(CTX, "send_email", EMAIL, ToolPolicyConfig())
    assert result.action == Action.SANITIZE
    assert safe == {**EMAIL, "to": "redacted@acme-clinic.example", "body": "已遮罩"}


async def test_duplicate_repeat_limit_and_pending() -> None:
    redis = AsyncMock()
    redis.eval.side_effect = [1, 2, 1]
    guard = ToolPolicyGuard(redis)
    cfg = ToolPolicyConfig(repeat_limit=1)
    seen: set[Any] = set()
    result, _ = await guard.evaluate(CTX, "get_appointment", {}, cfg, seen)
    assert result.action == Action.ALLOW
    result, _ = await guard.evaluate(CTX, "get_appointment", {}, cfg, seen)
    assert (result.action, result.reasons) == (Action.FLAG, ["tool_duplicate"])
    result, _ = await guard.evaluate(CTX, "get_appointment", {}, cfg, set())
    assert result.reasons == ["tool_repeat_limit"]
    result, _ = await guard.evaluate(CTX, "send_email", EMAIL, cfg, seen)
    assert result.reasons == ["tool_confirmation_required"]
    assert redis.eval.await_count == 3


async def test_timeout_retries_then_returns_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(*args: Any) -> Any:
        await asyncio.sleep(1)

    execution = AsyncMock(side_effect=slow)
    monkeypatch.setattr(clinic, "execute", execution)
    assert await execute_tool("get_appointment", {}, CTX.user_id, ToolPolicyConfig(
        timeout=0.01, max_retries=1,
    )) == (None, "tool_timeout")
    assert execution.await_count == 2


def test_defaults_and_policy_validation() -> None:
    balanced, strict, off = (get_default(name) for name in ("balanced", "strict", "off"))
    for policy in (balanced, strict, off):
        validate_guard_configs(policy, [ToolPolicyGuard], strict=False)
    cfg = ToolPolicyConfig.model_validate(strict.cfg("tool.policy"))
    assert (cfg.max_calls, cfg.repeat_limit) == (2, 3)
    assert set(cfg.require_confirmation) == {"send_email", "get_appointment"}
    assert balanced.enabled("tool.policy")
    assert not off.enabled("tool.policy")
    with pytest.raises(ValueError):
        ToolPolicyConfig(allowed_tools={"user": ["unknown"]})


async def test_mock_results_are_consistent() -> None:
    first = await clinic.execute("list_clinic_schedule", {"department": "皮膚科"}, "user-a")
    second = await clinic.execute("list_clinic_schedule", {"department": "皮膚科"}, "user-b")
    assert first == second
    result = await clinic.execute("get_appointment", {}, "abcdef12-1234")
    assert result["patient_id"] == "PABCDEF12"
    dates = [item["date"] for item in result["appointments"]]
    assert dates == sorted(dates)
    for item in result["appointments"]:
        assert item["weekday"] == clinic.weekday(date.fromisoformat(item["date"]))
