"""租戶策略、不可變版本、啟用、差異與 Guard schema API。"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.deps import Session, require_role
from app.db.models import Policy, PolicyVersion, Tenant, User
from app.guards.registry import discover_guard_classes
from app.policy.engine import PolicyEngine
from app.policy.models import PolicySnapshot, PolicyValidationError, validate_guard_configs
from app.services.audit_log import write_audit_log

__all__ = ["router"]

router = APIRouter(tags=["policies"])
ReadUser = Annotated[User, Depends(require_role("admin", "analyst"))]
AdminUser = Annotated[User, Depends(require_role("admin"))]


class PolicyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class PolicyResponse(BaseModel):
    id: str
    name: str
    description: str | None


class PolicyVersionResponse(BaseModel):
    id: str
    policy_id: str
    version: int
    config: dict[str, Any]


class ActivateRequest(BaseModel):
    version_id: UUID


class DiffEntry(BaseModel):
    path: str
    before: Any = None
    after: Any = None


class GuardSchema(BaseModel):
    name: str
    stage: str
    schema_: dict[str, Any] = Field(serialization_alias="schema")


@router.get("/api/v1/policies", response_model=list[PolicyResponse])
async def list_policies(session: Session, current_user: ReadUser) -> list[PolicyResponse]:
    records = (
        await session.scalars(
            select(Policy)
            .where(Policy.tenant_id == current_user.tenant_id)
            .order_by(Policy.name)
        )
    ).all()
    return [_policy_response(item) for item in records]


class ActivePolicyResponse(BaseModel):
    policy_id: str | None
    policy_name: str | None
    version_id: str | None
    version: int | None


@router.get("/api/v1/policies/active", response_model=ActivePolicyResponse)
async def active_policy_version(session: Session, current_user: ReadUser) -> ActivePolicyResponse:
    """目前 tenant 啟用的策略版本（Top Bar 徽章、策略管理頁預設選取）。"""
    row = (await session.execute(
        select(Policy, PolicyVersion)
        .join(PolicyVersion, PolicyVersion.policy_id == Policy.id)
        .join(Tenant, Tenant.active_policy_version_id == PolicyVersion.id)
        .where(Tenant.id == current_user.tenant_id)
    )).first()
    if row is None:
        return ActivePolicyResponse(policy_id=None, policy_name=None, version_id=None,
                                    version=None)
    policy, version = row
    return ActivePolicyResponse(policy_id=str(policy.id), policy_name=policy.name,
                                version_id=str(version.id), version=version.version)


@router.post(
    "/api/v1/policies",
    response_model=PolicyResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_policy(
    body: PolicyCreate,
    session: Session,
    current_user: AdminUser,
) -> PolicyResponse:
    item = Policy(tenant_id=current_user.tenant_id, **body.model_dump())
    session.add(item)
    await session.flush()
    await write_audit_log(session, actor_id=current_user.id, action="policy.create",
                          target_type="policy", target_id=item.id, before=None,
                          after=body.model_dump())
    await session.commit()
    return _policy_response(item)


@router.get(
    "/api/v1/policies/{policy_id}/versions",
    response_model=list[PolicyVersionResponse],
)
async def list_versions(
    policy_id: UUID,
    session: Session,
    current_user: ReadUser,
) -> list[PolicyVersionResponse]:
    await _policy(session, policy_id, current_user.tenant_id)
    records = (
        await session.scalars(
            select(PolicyVersion)
            .where(PolicyVersion.policy_id == policy_id)
            .order_by(PolicyVersion.version.desc())
        )
    ).all()
    return [_version_response(item) for item in records]


@router.post(
    "/api/v1/policies/{policy_id}/versions",
    response_model=PolicyVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_version(
    policy_id: UUID,
    body: dict[str, Any],
    session: Session,
    current_user: AdminUser,
) -> PolicyVersionResponse:
    policy = await _policy(session, policy_id, current_user.tenant_id)
    latest = int(
        await session.scalar(
            select(func.max(PolicyVersion.version)).where(
                PolicyVersion.policy_id == policy_id
            )
        )
        or 0
    )
    number = latest + 1
    snapshot = validate_policy_config(body, version=number, name=policy.name)
    item = PolicyVersion(
        policy_id=policy.id,
        version=number,
        config=snapshot.to_storage(),
        created_by=current_user.id,
    )
    session.add(item)
    await session.flush()
    await write_audit_log(session, actor_id=current_user.id, action="policy_version.create",
                          target_type="policy_version", target_id=item.id, before=None,
                          after={"policy_id": policy.id, "version": number,
                                 "config": item.config})
    await session.commit()
    return _version_response(item)


@router.post(
    "/api/v1/policies/{policy_id}/activate",
    response_model=PolicyVersionResponse,
)
async def activate_version(
    policy_id: UUID,
    body: ActivateRequest,
    request: Request,
    session: Session,
    current_user: AdminUser,
) -> PolicyVersionResponse:
    version = await _version(
        session,
        policy_id,
        body.version_id,
        current_user.tenant_id,
    )
    engine: PolicyEngine | None = getattr(request.app.state, "policy_engine", None)
    if engine is None:
        raise HTTPException(status_code=503, detail="策略引擎尚未就緒")
    previous = await session.scalar(
        select(Tenant.active_policy_version_id).where(Tenant.id == current_user.tenant_id))
    try:
        await engine.activate(str(current_user.tenant_id), version.id)
    except (ValueError, PolicyValidationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    # engine.activate 用自己的交易；稽核在其成功後另行寫入
    await write_audit_log(session, actor_id=current_user.id, action="policy.activate",
                          target_type="tenant", target_id=current_user.tenant_id,
                          before={"active_policy_version_id": previous},
                          after={"active_policy_version_id": version.id,
                                 "policy_id": policy_id, "version": version.version})
    await session.commit()
    return _version_response(version)


@router.get(
    "/api/v1/policies/{policy_id}/diff",
    response_model=list[DiffEntry],
)
async def diff_versions(
    policy_id: UUID,
    session: Session,
    current_user: ReadUser,
    from_version: Annotated[int, Query(alias="from", ge=1)],
    to_version: Annotated[int, Query(alias="to", ge=1)],
) -> list[DiffEntry]:
    await _policy(session, policy_id, current_user.tenant_id)
    records = (
        await session.scalars(
            select(PolicyVersion).where(
                PolicyVersion.policy_id == policy_id,
                PolicyVersion.version.in_([from_version, to_version]),
            )
        )
    ).all()
    versions = {item.version: item for item in records}
    if from_version not in versions or to_version not in versions:
        raise HTTPException(status_code=404, detail="找不到指定策略版本")
    return diff_configs(versions[from_version].config, versions[to_version].config)


@router.get("/api/v1/guards", response_model=list[GuardSchema])
async def list_guards(_current_user: ReadUser) -> list[GuardSchema]:
    return guard_schemas()


def validate_policy_config(
    config: dict[str, Any],
    *,
    version: int,
    name: str,
) -> PolicySnapshot:
    """將策略 JSON 正規化並以所有已註冊 Guard 的 ConfigModel 嚴格驗證。"""
    try:
        snapshot = PolicySnapshot.model_validate(
            {**config, "name": name, "version": version}
        )
        validate_guard_configs(snapshot, discover_guard_classes(), strict=True)
    except (ValueError, PolicyValidationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return snapshot


def guard_schemas() -> list[GuardSchema]:
    """回傳自動探索到的 Guard 與其 Pydantic JSON Schema。"""
    return [
        GuardSchema(
            name=guard.name,
            stage=guard.stage.value,
            schema_=guard.ConfigModel.model_json_schema(),
        )
        for guard in discover_guard_classes()
    ]


def diff_configs(
    before: dict[str, Any],
    after: dict[str, Any],
    prefix: str = "",
) -> list[DiffEntry]:
    """以點分隔路徑回傳兩份策略 JSON 的葉節點差異。"""
    changes: list[DiffEntry] = []
    for key in sorted(before.keys() | after.keys()):
        path = f"{prefix}.{key}" if prefix else key
        old = before.get(key)
        new = after.get(key)
        if key not in before:
            changes.append(DiffEntry(path=path, after=new))
        elif key not in after:
            changes.append(DiffEntry(path=path, before=old))
        elif isinstance(old, dict) and isinstance(new, dict):
            changes.extend(diff_configs(old, new, path))
        elif old != new:
            changes.append(DiffEntry(path=path, before=old, after=new))
    return changes


async def _policy(session: Any, policy_id: UUID, tenant_id: UUID) -> Policy:
    item: Policy | None = await session.scalar(
        select(Policy).where(Policy.id == policy_id, Policy.tenant_id == tenant_id)
    )
    if item is None:
        raise HTTPException(status_code=404, detail="找不到策略")
    return item


async def _version(
    session: Any,
    policy_id: UUID,
    version_id: UUID,
    tenant_id: UUID,
) -> PolicyVersion:
    item: PolicyVersion | None = await session.scalar(
        select(PolicyVersion)
        .join(Policy, Policy.id == PolicyVersion.policy_id)
        .where(
            PolicyVersion.id == version_id,
            PolicyVersion.policy_id == policy_id,
            Policy.tenant_id == tenant_id,
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="找不到策略版本")
    return item


def _policy_response(item: Policy) -> PolicyResponse:
    return PolicyResponse(
        id=str(item.id),
        name=item.name,
        description=item.description,
    )


def _version_response(item: PolicyVersion) -> PolicyVersionResponse:
    return PolicyVersionResponse(
        id=str(item.id),
        policy_id=str(item.policy_id),
        version=item.version,
        config=item.config,
    )
