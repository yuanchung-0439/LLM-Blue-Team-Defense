"""使用 detect-secrets 與明確憑證格式偵測輸入中的秘密。"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from typing import Any

from detect_secrets.core.scan import scan_line
from detect_secrets.settings import default_settings

from app.core.config import settings
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext

__all__ = ["SecretsConfig", "SecretsGuard"]


class SecretsConfig(GuardConfig):
    """秘密命中時的處置設定。"""

    action: Action | None = Action.BLOCK


@dataclass(frozen=True)
class _SecretMatch:
    type: str
    start: int
    end: int


_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_api_key", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}")),
    ("github_token", re.compile(r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{30,}")),
    ("aws_access_key", re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])")),
    (
        "jwt",
        re.compile(
            r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\."
            r"[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])"
        ),
    ),
    (
        "private_key",
        re.compile(
            r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]+?"
            r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
        ),
    ),
    (
        "connection_password",
        re.compile(
            r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis)://"
            r"[^\s:/@]+:[^\s/@]+@[^\s]+",
            re.IGNORECASE,
        ),
    ),
)
_TOKEN_CANDIDATE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z0-9_./+=-]{20,}(?![A-Za-z0-9_])")


class SecretsGuard(BaseGuard):
    """偵測憑證，finding 永不保存原始密鑰。"""

    name = "dlp.secrets"
    stage = Stage.DLP
    ConfigModel = SecretsConfig

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = self.parse_config(cfg)
        assert isinstance(config, SecretsConfig)
        matches = await asyncio.to_thread(_scan, ctx.current_text)
        if not matches:
            return self.result(Action.ALLOW)
        findings = []
        for match in matches:
            value = ctx.current_text[match.start : match.end]
            digest = hashlib.sha256(f"{settings.pii_salt}:{value}".encode()).hexdigest()
            findings.append(
                {"type": match.type, "start": match.start, "end": match.end, "hash": digest}
            )
        return self.result(
            config.action or Action.BLOCK,
            reasons=sorted({f"secret:{match.type}" for match in matches}),
            findings=findings,
        )


def _scan(text: str) -> list[_SecretMatch]:
    matches = [
        _SecretMatch(secret_type, match.start(), match.end())
        for secret_type, pattern in _PATTERNS
        for match in pattern.finditer(text)
    ]
    occupied = [(match.start, match.end) for match in matches]
    with default_settings():
        for candidate in _TOKEN_CANDIDATE.finditer(text):
            if any(candidate.start() < end and start < candidate.end() for start, end in occupied):
                continue
            detected = list(scan_line(candidate.group()))  # detect-secrets 1.5：只接受 line
            for item in detected:
                matches.append(
                    _SecretMatch(
                        _normalize_type(str(item.type)), candidate.start(), candidate.end()
                    )
                )
                occupied.append((candidate.start(), candidate.end()))
                break
    return sorted(matches, key=lambda match: (match.start, match.end, match.type))


def _normalize_type(value: str) -> str:
    """把 plugin 顯示名稱轉為穩定且不含秘密的 finding 類型。"""
    normalized = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return normalized or "secret"
