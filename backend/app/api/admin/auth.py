"""管理端登入與目前使用者端點。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.deps import Session, get_current_user
from app.core.security import LoginRateLimiter, create_access_token, verify_password
from app.db.models import User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
login_limiter = LoginRateLimiter()


class LoginRequest(BaseModel):
    """登入帳密。"""

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=72)


class TokenResponse(BaseModel):
    """Bearer access token。"""

    access_token: str
    token_type: str = "bearer"


class CurrentUserResponse(BaseModel):
    """前端需要的目前使用者摘要。"""

    id: str
    username: str
    role: str
    tenant_id: str


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, session: Session) -> TokenResponse:
    """比對 bcrypt 後簽發 JWT；每帳號五分鐘最多五次失敗。"""
    retry_after = login_limiter.retry_after(body.username)
    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="登入失敗次數過多，請稍後再試",
            headers={"Retry-After": str(retry_after)},
        )
    user = await session.scalar(select(User).where(User.username == body.username))
    if user is None or not verify_password(body.password, user.password_hash):
        login_limiter.record_failure(body.username)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="帳號或密碼錯誤")
    login_limiter.reset(body.username)
    return TokenResponse(
        access_token=create_access_token(
            subject=str(user.id), role=user.role, tenant_id=str(user.tenant_id)
        )
    )


@router.get("/me", response_model=CurrentUserResponse)
async def me(user: Annotated[User, Depends(get_current_user)]) -> CurrentUserResponse:
    """回傳 JWT 對應的使用者摘要。"""
    return CurrentUserResponse(
        id=str(user.id),
        username=user.username,
        role=user.role,
        tenant_id=str(user.tenant_id),
    )
