"""使用 detect-secrets 與明確憑證格式偵測輸入中的秘密。"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from threading import Lock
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
_SECRET_CONTEXT = re.compile(
    r"pass(?:word|wd)?|pwd|secret|token|api[ _-]?key|access[ _-]?key|private[ _-]?key|"
    r"credential|bearer|auth|密碼|密鑰|金鑰|憑證|私鑰|口令",
    re.IGNORECASE,
)
_CONTEXT_WINDOW = 30
"""高熵字串前方多少字元內要出現秘密上下文詞。"""
_SCAN_SETTINGS_LOCK = Lock()


_ASSIGNMENT = re.compile(
    r"(?:pass(?:word|wd)?|pwd|secret|token|api[ _-]?key|access[ _-]?key|密碼|密鑰|金鑰|口令)"
    r"[\"']?\s*[:=：]\s*[\"']?(?P<value>[!-~]{8,})",
    re.IGNORECASE,
)


def _assignment_matches(text: str) -> list[_SecretMatch]:
    """「關鍵字 = 值」：值需 ≥ 8 個可見 ASCII 且同時含字母與數字（排除 rotation、sk-short 等）。"""
    out = []
    for m in _ASSIGNMENT.finditer(text):
        value = m.group("value").rstrip("\"',;")
        if len(value) < 8 or len(set(value)) < 4 or not (
            re.search(r"[0-9]", value) and re.search(r"[A-Za-z]", value)
        ):
            continue
        out.append(_SecretMatch("keyword_assignment", m.start("value"),
                                m.start("value") + len(value)))
    return out


def _has_secret_context(text: str, start: int) -> bool:
    return bool(_SECRET_CONTEXT.search(text[max(0, start - _CONTEXT_WINDOW):start]))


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
    for match in _assignment_matches(text):
        if not any(match.start < end and start < match.end for start, end in occupied):
            matches.append(match)
            occupied.append((match.start, match.end))
    # detect-secrets 設定是程序共用的，防護與稽核掃描不可同時切換。
    with _SCAN_SETTINGS_LOCK, default_settings():
        for candidate in _TOKEN_CANDIDATE.finditer(text):
            if any(candidate.start() < end and start < candidate.end() for start, end in occupied):
                continue
            detected = list(scan_line(candidate.group()))  # detect-secrets 1.5：只接受 line
            for item in detected:
                secret_type = _normalize_type(str(item.type))
                # UUID、雜湊、URL、base64 文字的熵值都很高（實測 20/20 誤擋），
                # 高熵類只在前方有秘密上下文詞時才算命中；其他外掛（特定服務格式）照舊
                if "high_entropy" in secret_type and not _has_secret_context(
                    text, candidate.start()
                ):
                    continue
                matches.append(_SecretMatch(secret_type, candidate.start(), candidate.end()))
                occupied.append((candidate.start(), candidate.end()))
                break
    return sorted(matches, key=lambda match: (match.start, match.end, match.type))


def _normalize_type(value: str) -> str:
    """把 plugin 顯示名稱轉為穩定且不含秘密的 finding 類型。"""
    normalized = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return normalized or "secret"
