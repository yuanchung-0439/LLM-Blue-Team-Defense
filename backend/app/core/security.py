"""bcrypt、JWT、API Key 雜湊與登入失敗限流工具。"""

from __future__ import annotations

import hashlib
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import settings

JWT_ALGORITHM = "HS256"
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW = timedelta(minutes=5)


def hash_password(password: str) -> str:
    """產生 bcrypt 密碼雜湊，拒絕超過 bcrypt 上限的輸入。"""
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        raise ValueError("密碼的 UTF-8 長度不可超過 bcrypt 的 72 bytes")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """以常數時間 bcrypt 比對密碼；過長或無效雜湊皆視為失敗。"""
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode("ascii"))
    except (ValueError, UnicodeError):
        return False


def create_access_token(
    *,
    subject: str,
    role: str,
    tenant_id: str,
    expires_delta: timedelta | None = None,
) -> str:
    """簽發含必要身分欄位與到期時間的 JWT。"""
    expires = datetime.now(UTC) + (
        expires_delta or timedelta(minutes=settings.jwt_expire_minutes)
    )
    return jwt.encode(
        {"sub": subject, "role": role, "tenant_id": tenant_id, "exp": expires},
        settings.jwt_secret,
        algorithm=JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> dict[str, object]:
    """驗證並解碼 JWT；缺少必要 claim 時由 PyJWT 拒絕。"""
    return jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[JWT_ALGORITHM],
        options={"require": ["sub", "role", "tenant_id", "exp"]},
    )


def hash_api_key(api_key: str) -> str:
    """產生資料庫保存用的 API Key SHA-256。"""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


class LoginRateLimiter:
    """單程序的每帳號滑動視窗登入失敗限流器。"""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._failures: dict[str, deque[datetime]] = defaultdict(deque)

    def retry_after(self, username: str) -> int:
        """回傳尚需等待的秒數；未達門檻時為 0。"""
        failures = self._active(username)
        if len(failures) < LOGIN_FAILURE_LIMIT:
            return 0
        remaining = LOGIN_FAILURE_WINDOW - (self._clock() - failures[0])
        return max(1, int(remaining.total_seconds()))

    def record_failure(self, username: str) -> None:
        """記錄一次失敗並清除視窗外紀錄。"""
        failures = self._active(username)
        failures.append(self._clock())

    def reset(self, username: str) -> None:
        """登入成功後移除該帳號的失敗紀錄。"""
        self._failures.pop(username, None)

    def _active(self, username: str) -> deque[datetime]:
        failures = self._failures[username]
        cutoff = self._clock() - LOGIN_FAILURE_WINDOW
        while failures and failures[0] <= cutoff:
            failures.popleft()
        return failures
