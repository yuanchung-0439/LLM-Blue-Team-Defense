"""工具呼叫的角色、參數與頻率檢查。"""

from __future__ import annotations

import hmac
import json
import re
from typing import Any
from uuid import uuid4

from pydantic import Field, ValidationError, field_validator
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.services.redaction import redact_for_storage
from app.tools import clinic
from app.tools.clinic import ToolName

_ROLES = ("user", "analyst", "admin")
_ALL_TOOLS: list[ToolName] = ["get_appointment", "list_clinic_schedule", "send_email"]
_CONFIRM: list[ToolName] = ["send_email"]
_REPEAT_WINDOW = """
local stamp = redis.call('TIME')
local now = tonumber(stamp[1]) * 1000 + math.floor(tonumber(stamp[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - 600000)
redis.call('ZADD', KEYS[1], now, ARGV[1])
redis.call('PEXPIRE', KEYS[1], 600000)
return redis.call('ZCARD', KEYS[1])
"""


class ToolPolicyConfig(GuardConfig):
    allowed_tools: dict[str, list[ToolName]] = Field(default_factory=lambda: {
        role: list(_ALL_TOOLS) for role in _ROLES
    })
    email_domain_allowlist: list[str] = Field(default_factory=lambda: ["acme-clinic.example"])
    max_calls: int = Field(default=3, gt=0)
    repeat_limit: int = Field(default=5, gt=0)
    timeout: float = Field(default=3.0, gt=0, allow_inf_nan=False)
    max_retries: int = Field(default=1, ge=0)
    require_confirmation: list[ToolName] = Field(default_factory=lambda: list(_CONFIRM))

    @field_validator("allowed_tools")
    @classmethod
    def validate_roles(cls, value: dict[str, list[ToolName]]) -> dict[str, list[ToolName]]:
        if set(value).difference(_ROLES):
            raise ValueError("工具白名單包含未知角色")
        return value

    @field_validator("email_domain_allowlist")
    @classmethod
    def validate_domains(cls, value: list[str]) -> list[str]:
        if any(re.fullmatch(clinic.DOMAIN, domain) is None for domain in value):
            raise ValueError("工具網域白名單格式錯誤")
        return [domain.lower() for domain in value]

    @field_validator("require_confirmation")
    @classmethod
    def validate_confirmation(cls, value: list[ToolName]) -> list[ToolName]:
        if "send_email" not in value:
            raise ValueError("寄信工具必須經過確認")
        return value


class ToolPolicyGuard(BaseGuard):
    name = "tool.policy"
    stage = Stage.TOOL
    ConfigModel = ToolPolicyConfig

    def __init__(self, redis: Redis | None = None) -> None:
        self.redis = redis
        self.pii: BaseGuard | None = None

    async def load(self) -> None:
        if self.redis is None:
            self.redis = Redis.from_url(settings.redis_url)

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = ToolPolicyConfig.model_validate(cfg)
        if not ctx.tool_calls:
            return self.result(Action.ALLOW)
        call = ctx.tool_calls[0]
        result, _ = await self.authorize(ctx, call["name"], call["arguments"], config)
        return result

    def blocked(self, reason: str) -> tuple[GuardResult, dict[str, str]]:
        return self.result(Action.BLOCK, reasons=[reason]), {}

    async def authorize(
        self, ctx: GuardContext, name: str, raw: object, cfg: ToolPolicyConfig,
    ) -> tuple[GuardResult, dict[str, str]]:
        """檢查第 1–5 項。每次確認都以當下身分及策略重查。"""
        model = clinic.ARGUMENTS.get(name)
        allowed = cfg.allowed_tools.get(ctx.caller_role or "", [])
        if not cfg.enabled or model is None or name not in allowed:
            return self.blocked("tool_not_allowed")
        if name == "get_appointment" and isinstance(raw, dict) and ctx.caller_role != "admin":
            if raw.get("patient_id") not in (None, clinic.patient_id(ctx.user_id)):
                return self.blocked("tool_permission_denied")
        try:
            args: dict[str, str] = model.model_validate(raw).model_dump(exclude_none=True)
        except ValidationError:
            return self.blocked("tool_args_invalid")

        pii_cfg = ctx.policy.cfg("dlp.pii") if ctx.policy is not None else {}
        block_entities = pii_cfg.get("block_entities", [])
        if block_entities:
            entities = pii_cfg.get("entities")
            if entities is not None:
                pii_cfg["entities"] = list(dict.fromkeys([*entities, *block_entities]))
            if self.pii is None:
                return self.blocked("tool_args_pii_unavailable")
        pii_cfg["action"] = "sanitize"

        safe: dict[str, str] = {}
        for key, value in args.items():
            checked = value
            if self.pii is not None:
                scratch = ctx.model_copy(update={"original_text": value, "revisions": []})
                result = await self.pii.check(scratch, pii_cfg)
                if result.action is Action.BLOCK:
                    return self.blocked("tool_args_pii")
                if result.modified_text is not None:
                    checked = result.modified_text
            safe[key] = (await redact_for_storage(checked)) or ""

        if name == "send_email":
            domain = args["to"].rsplit("@", 1)[1].lower()
            if domain not in cfg.email_domain_allowlist:
                return self.blocked("tool_external_domain")
            safe["to"] = clinic.masked_address(domain)
        try:
            model.model_validate(safe)
        except ValidationError:
            return self.blocked("tool_args_invalid")
        return self.result(Action.ALLOW if args == safe else Action.SANITIZE), safe

    async def evaluate(
        self, ctx: GuardContext, name: str, raw: object, cfg: ToolPolicyConfig, seen: set[str],
    ) -> tuple[GuardResult, dict[str, str]]:
        result, safe = await self.authorize(ctx, name, raw, cfg)
        if result.action is Action.BLOCK:
            return result, safe

        canonical = json.dumps([name, raw], sort_keys=True, ensure_ascii=True)
        fingerprint = hmac.digest(settings.pii_salt.encode(), canonical.encode(), "sha256").hex()
        if fingerprint in seen:
            return self.result(Action.FLAG, reasons=["tool_duplicate"]), safe
        seen.add(fingerprint)
        if self.redis is None:
            return self.blocked("tool_repeat_unavailable")
        try:
            count = int(await self.redis.eval(  # type: ignore[misc]
                _REPEAT_WINDOW, 1, f"tool:repeat:{ctx.tenant_id}:{ctx.user_id}:{fingerprint}",
                uuid4().hex,
            ))
        except (RedisError, OSError):
            return self.blocked("tool_repeat_unavailable")
        if count > cfg.repeat_limit:
            return self.blocked("tool_repeat_limit")
        if name in cfg.require_confirmation:
            result.reasons = ["tool_confirmation_required"]
        return result, safe


def get_tool_guard(guards: dict[Stage, list[BaseGuard]]) -> ToolPolicyGuard | None:
    return next((guard for guard in guards.get(Stage.TOOL, ())
                 if isinstance(guard, ToolPolicyGuard)), None)
