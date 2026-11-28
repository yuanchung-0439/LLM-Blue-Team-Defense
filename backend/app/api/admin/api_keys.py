"""管理端 API Key 建立、列表與撤銷端點。"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.deps import Session, require_role
from app.core.security import hash_api_key
from app.db.models import ApiKey, User
from app.services.audit_log import write_audit_log

__all__ = ["router"]

router = APIRouter(prefix="/api/v1/api-keys", tags=["api-keys"])
AdminUser = Annotated[User, Depends(require_role("admin"))]


class ApiKeyCreate(BaseModel):
    """新金鑰的限制與可選綁定使用者。"""

    user_id: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    rate_limit_rpm: int = Field(default=60, ge=1, le=100_000)
    daily_token_budget: int | None = Field(default=None, ge=0)


class ApiKeyCreated(BaseModel):
    """建立回應；`key` 明文只在本次回應出現。"""

    id: str
    key: str
    name: str | None
    prefix: str
    rate_limit_rpm: int
    daily_token_budget: int | None


class ApiKeySummary(BaseModel):
    """列表安全摘要，不包含明文或雜湊。"""

    id: str
    name: str | None
    user_id: UUID | None
    owner_username: str | None
    prefix: str
    rate_limit_rpm: int
    daily_token_budget: int | None
    revoked_at: datetime | None
    created_at: datetime


@router.post("", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: ApiKeyCreate, session: Session, current_user: AdminUser
) -> ApiKeyCreated:
    """產生高熵金鑰，資料庫只保存 SHA-256。"""
    if body.user_id is not None:
        owner = await session.scalar(
            select(User).where(
                User.id == body.user_id, User.tenant_id == current_user.tenant_id
            )
        )
        if owner is None:
            raise HTTPException(status_code=404, detail="找不到同租戶使用者")
    key = f"sk-bt-{secrets.token_urlsafe(32)}"
    prefix = key[:12]
    record = ApiKey(
        tenant_id=current_user.tenant_id,
        user_id=body.user_id or current_user.id,
        name=body.name,
        key_prefix=prefix,
        key_hash=hash_api_key(key),
        rate_limit_rpm=body.rate_limit_rpm,
        daily_token_budget=body.daily_token_budget,
    )
    session.add(record)
    await session.flush()
    response = ApiKeyCreated(
        id=str(record.id),
        key=key,
        name=record.name,
        prefix=prefix,
        rate_limit_rpm=record.rate_limit_rpm,
        daily_token_budget=record.daily_token_budget,
    )
    # 稽核快照不含明文金鑰與雜湊
    await write_audit_log(session, actor_id=current_user.id, action="api_key.create",
                          target_type="api_key", target_id=record.id, before=None,
                          after={"prefix": prefix, "name": record.name,
                                 "user_id": record.user_id,
                                 "rate_limit_rpm": record.rate_limit_rpm,
                                 "daily_token_budget": record.daily_token_budget})
    await session.commit()
    return response


@router.get("", response_model=list[ApiKeySummary])
async def list_api_keys(session: Session, current_user: AdminUser) -> list[ApiKeySummary]:
    """列出同租戶金鑰的非敏感欄位。"""
    records = (
        await session.execute(
            select(ApiKey, User.username)
            .outerjoin(User, (User.id == ApiKey.user_id) & (User.tenant_id == ApiKey.tenant_id))
            .where(ApiKey.tenant_id == current_user.tenant_id)
            .order_by(ApiKey.created_at.desc())
        )
    ).all()
    return [
        ApiKeySummary(
            id=str(record.id),
            name=record.name,
            user_id=record.user_id,
            owner_username=username,
            prefix=record.key_prefix,
            rate_limit_rpm=record.rate_limit_rpm,
            daily_token_budget=record.daily_token_budget,
            revoked_at=record.revoked_at,
            created_at=record.created_at,
        )
        for record, username in records
    ]


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    key_id: UUID, session: Session, current_user: AdminUser
) -> Response:
    """撤銷同租戶金鑰；重複撤銷保持冪等。"""
    record = await session.scalar(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == current_user.tenant_id)
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到 API Key")
    if record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        await write_audit_log(session, actor_id=current_user.id, action="api_key.revoke",
                              target_type="api_key", target_id=record.id,
                              before={"prefix": record.key_prefix, "name": record.name,
                                      "revoked_at": None},
                              after={"prefix": record.key_prefix, "name": record.name,
                                     "revoked_at": record.revoked_at})
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
