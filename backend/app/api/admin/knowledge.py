"""知識庫管理 API。"""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import ColumnElement, and_, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Session, require_role
from app.db.models import Document, DocumentChunk, User
from app.knowledge.ingest import enqueue_ingest, ingest_job, prepare_document
from app.schemas.knowledge import (
    DOCUMENT_STATUSES,
    ChunkInfo,
    DocumentDetail,
    DocumentInfo,
    DocumentInput,
    DocumentPage,
    DocumentStatus,
)
from app.services.audit_log import write_audit_log
from app.services.redaction import redact_for_storage

router = APIRouter(prefix="/api/v1/knowledge/documents", tags=["knowledge"])
Admin = Annotated[User, Depends(require_role("admin"))]
Reader = Annotated[User, Depends(require_role("admin", "analyst"))]


@router.post("", status_code=201)
async def create_document(
    body: DocumentInput, request: Request, session: Session, actor: Admin,
) -> DocumentInfo:
    document = await prepare_document(session, actor.tenant_id, body, actor.username)
    await session.commit()
    response = DocumentInfo.model_validate(document)
    if not await enqueue_ingest(document.id):
        await ingest_job({"guards": getattr(request.app.state, "guards", {})}, str(document.id))
    return response


@router.get("")
async def list_documents(
    session: Session,
    actor: Reader,
    status: DocumentStatus | Literal[""] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | Literal[""] | None = None,
) -> DocumentPage:
    scope = _readable(actor)
    query = select(Document).where(scope)
    if status:
        query = query.where(Document.status == status)
    if cursor:
        previous = await session.scalar(select(Document).where(scope, Document.id == cursor))
        if previous is None:
            raise HTTPException(status_code=422, detail="無效的分頁游標")
        query = query.where(tuple_(Document.created_at, Document.id) <
                            (previous.created_at, previous.id))
    rows = (await session.scalars(
        query.order_by(Document.created_at.desc(), Document.id.desc()).limit(limit + 1),
    )).all()
    counts = dict.fromkeys(DOCUMENT_STATUSES, 0)
    for state, count in await session.execute(
        select(Document.status, func.count()).where(scope).group_by(Document.status),
    ):
        counts[state] = count
    return DocumentPage(
        items=[DocumentInfo.model_validate(row) for row in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        counts=counts,
    )


def _readable(actor: User) -> ColumnElement[bool]:
    """同租戶；非 admin 另套用文件的角色限制，與檢索時的 ACL 一致。"""
    scope: ColumnElement[bool] = Document.tenant_id == actor.tenant_id
    if actor.role != "admin":
        scope = and_(scope, or_(
            Document.acl_roles.is_(None), Document.acl_roles.contains([actor.role]),
        ))
    return scope


async def _tenant_document(
    session: AsyncSession, actor: User, document_id: UUID, *, lock: bool = False,
) -> Document:
    query = select(Document).where(_readable(actor), Document.id == document_id)
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(status_code=404, detail="找不到知識庫文件")
    return row


@router.get("/{document_id}")
async def document_detail(document_id: UUID, session: Session, actor: Reader) -> DocumentDetail:
    row = await _tenant_document(session, actor, document_id)
    chunks = (await session.scalars(select(DocumentChunk).where(
        DocumentChunk.document_id == row.id,
    ).order_by(DocumentChunk.index))).all()
    return DocumentDetail(
        **DocumentInfo.model_validate(row).model_dump(),
        chunks=[ChunkInfo.model_validate(chunk) for chunk in chunks],
    )


@router.post("/{document_id}/release")
async def release_document(document_id: UUID, session: Session, actor: Admin) -> DocumentInfo:
    row = await _tenant_document(session, actor, document_id, lock=True)
    if row.status != "quarantined":
        raise HTTPException(status_code=409, detail="僅能釋放隔離中的文件")
    before = DocumentInfo.model_validate(row)
    row.status = "ready"
    row.released_by = await redact_for_storage(actor.username)
    row.released_at = datetime.now(UTC)
    return await _commit_change(session, actor, row, "release", before)


@router.post("/{document_id}/quarantine")
async def quarantine_document(document_id: UUID, session: Session, actor: Admin) -> DocumentInfo:
    row = await _tenant_document(session, actor, document_id, lock=True)
    if row.status != "ready":
        raise HTTPException(status_code=409, detail="僅能隔離已完成的文件")
    before = DocumentInfo.model_validate(row)
    row.status = "quarantined"
    return await _commit_change(session, actor, row, "quarantine", before)


@router.delete("/{document_id}", status_code=204)
async def delete_document(document_id: UUID, session: Session, actor: Admin) -> None:
    row = await _tenant_document(session, actor, document_id, lock=True)
    await write_audit_log(
        session, actor_id=actor.id, action="knowledge.delete", target_type="document",
        target_id=row.id, before=DocumentInfo.model_validate(row).model_dump(), after=None,
    )
    await session.delete(row)
    await session.commit()


async def _commit_change(
    session: AsyncSession, actor: User, row: Document, action: str, before: DocumentInfo,
) -> DocumentInfo:
    after = DocumentInfo.model_validate(row)
    await write_audit_log(
        session, actor_id=actor.id, action=f"knowledge.{action}", target_type="document",
        target_id=row.id, before=before.model_dump(), after=after.model_dump(),
    )
    await session.commit()
    return after
