"""FastAPI 的 JWT、角色與 Gateway 呼叫者依賴。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token, hash_api_key
from app.db.models import ApiKey, User
from app.db.session import get_session

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)
Token = Annotated[str | None, Depends(oauth2_scheme)]
Session = Annotated[AsyncSession, Depends(get_session)]


@dataclass(frozen=True)
class AuthenticatedCaller:
    """符合 GuardContext.Caller protocol 的已驗證呼叫者。"""

    user_id: str
    tenant_id: str
    api_key_id: str | None = None
    role: str | None = "user"


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="無效或已過期的認證資訊",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(token: Token, session: Session) -> User:
    """驗證 JWT 並載入仍存在的使用者。"""
    if not token:
        raise _unauthorized()
    try:
        payload = decode_access_token(token)
        user_id = UUID(str(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _unauthorized() from None
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise _unauthorized()
    return user


def require_role(*roles: str) -> Callable[[User], Awaitable[User]]:
    """建立限定角色的 FastAPI dependency。"""

    async def dependency(user: Annotated[User, Depends(get_current_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="權限不足")
        return user

    return dependency


async def get_caller(token: Token, session: Session) -> AuthenticatedCaller:
    """Gateway 同時接受 JWT 與 `sk-bt-` API Key。"""
    if not token:
        raise _unauthorized()
    if token.startswith("sk-bt-"):
        row = (await session.execute(
            select(ApiKey, User.role)
            .outerjoin(User, (User.id == ApiKey.user_id) & (User.tenant_id == ApiKey.tenant_id))
            .where(ApiKey.key_hash == hash_api_key(token), ApiKey.revoked_at.is_(None))
        )).one_or_none()
        if row is None:
            raise _unauthorized()
        record, role = row
        return AuthenticatedCaller(
            user_id=str(record.user_id or record.id),
            tenant_id=str(record.tenant_id),
            api_key_id=str(record.id),
            role=role,
        )
    user = await get_current_user(token, session)
    return AuthenticatedCaller(user_id=str(user.id), tenant_id=str(user.tenant_id), role=user.role)
