"""租戶詞庫、詞條、CSV 匯入與即時測試 API。"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.deps import Session, require_role
from app.db.models import Keyword, KeywordDictionary, User
from app.db.repos.keywords import KeywordEntry
from app.guards.dlp.keyword import KeywordGuard, squash
from app.pipeline.context import GuardContext
from app.services.audit_log import write_audit_log
from app.services.pubsub import DICT_CHANNEL, publish

__all__ = ["router"]

router = APIRouter(prefix="/api/v1/dictionaries", tags=["dictionaries"])
ReadUser = Annotated[User, Depends(require_role("admin", "analyst"))]
AdminUser = Annotated[User, Depends(require_role("admin"))]


class DictionaryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=100)
    enabled: bool = True


class DictionaryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    enabled: bool | None = None


class DictionaryResponse(BaseModel):
    id: str
    name: str
    category: str
    version: int
    enabled: bool
    keyword_count: int = 0


class KeywordInput(BaseModel):
    term: str = Field(min_length=1, max_length=256)
    match_type: Literal["exact", "regex", "fuzzy", "pinyin"] = "exact"
    severity: int = Field(default=2, ge=1, le=4)
    action: Literal["allow", "sanitize", "flag", "block"] = "block"
    is_allowlist: bool = False
    note: str | None = None


class KeywordPatch(BaseModel):
    term: str | None = Field(default=None, min_length=1, max_length=256)
    match_type: Literal["exact", "regex", "fuzzy", "pinyin"] | None = None
    severity: int | None = Field(default=None, ge=1, le=4)
    action: Literal["allow", "sanitize", "flag", "block"] | None = None
    is_allowlist: bool | None = None
    note: str | None = None


class KeywordResponse(BaseModel):
    id: str
    term: str
    match_type: str
    severity: int
    action: str
    is_allowlist: bool
    note: str | None


class DictionaryTestRequest(BaseModel):
    text: str
    dictionary_ids: list[UUID] | None = None


class DictionaryTestResponse(BaseModel):
    normalized_text: str
    decision: str
    matches: list[dict[str, object]]


@router.get("", response_model=list[DictionaryResponse])
async def list_dictionaries(session: Session, current_user: ReadUser) -> list[DictionaryResponse]:
    rows = (
        await session.execute(
            select(KeywordDictionary, func.count(Keyword.id))
            .outerjoin(Keyword, Keyword.dictionary_id == KeywordDictionary.id)
            .where(KeywordDictionary.tenant_id == current_user.tenant_id)
            .group_by(KeywordDictionary.id)
            .order_by(KeywordDictionary.name)
        )
    ).all()
    return [_dictionary_response(item, count) for item, count in rows]


@router.post("", response_model=DictionaryResponse, status_code=status.HTTP_201_CREATED)
async def create_dictionary(
    body: DictionaryCreate, session: Session, current_user: AdminUser
) -> DictionaryResponse:
    item = KeywordDictionary(tenant_id=current_user.tenant_id, **body.model_dump())
    session.add(item)
    await session.flush()
    await write_audit_log(session, actor_id=current_user.id, action="dictionary.create",
                          target_type="keyword_dictionary", target_id=item.id, before=None,
                          after=_dict_snap(item))
    await session.commit()
    await publish(DICT_CHANNEL)
    return _dictionary_response(item, 0)


@router.patch("/{dictionary_id}", response_model=DictionaryResponse)
async def update_dictionary(
    dictionary_id: UUID, body: DictionaryPatch, session: Session, current_user: AdminUser
) -> DictionaryResponse:
    item = await _dictionary(session, dictionary_id, current_user.tenant_id)
    updates = body.model_dump(exclude_unset=True)
    if any(value is None for value in updates.values()):
        raise HTTPException(status_code=422, detail="詞庫欄位不可設為 null")
    before = _dict_snap(item)
    for key, value in updates.items():
        setattr(item, key, value)
    item.version += 1
    await write_audit_log(session, actor_id=current_user.id, action="dictionary.update",
                          target_type="keyword_dictionary", target_id=item.id, before=before,
                          after=_dict_snap(item))
    await session.commit()
    await publish(DICT_CHANNEL)
    count = await session.scalar(
        select(func.count(Keyword.id)).where(Keyword.dictionary_id == item.id)
    )
    return _dictionary_response(item, int(count or 0))


@router.delete("/{dictionary_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dictionary(
    dictionary_id: UUID, session: Session, current_user: AdminUser
) -> Response:
    item = await _dictionary(session, dictionary_id, current_user.tenant_id)
    await write_audit_log(session, actor_id=current_user.id, action="dictionary.delete",
                          target_type="keyword_dictionary", target_id=item.id,
                          before=_dict_snap(item), after=None)
    await session.delete(item)
    await session.commit()
    await publish(DICT_CHANNEL)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{dictionary_id}/keywords", response_model=list[KeywordResponse])
async def list_keywords(
    dictionary_id: UUID,
    session: Session,
    current_user: ReadUser,
    page: int = 1,
    page_size: int = 50,
    search: str | None = None,
) -> list[KeywordResponse]:
    await _dictionary(session, dictionary_id, current_user.tenant_id)
    statement = select(Keyword).where(Keyword.dictionary_id == dictionary_id)
    if search:
        statement = statement.where(Keyword.term.ilike(f"%{search}%"))
    records = (
        await session.scalars(
            statement.order_by(Keyword.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return [_keyword_response(item) for item in records]


@router.post("/{dictionary_id}/keywords", response_model=KeywordResponse, status_code=201)
async def create_keyword(
    dictionary_id: UUID, body: KeywordInput, session: Session, current_user: AdminUser
) -> KeywordResponse:
    dictionary = await _dictionary(session, dictionary_id, current_user.tenant_id)
    await _validate_keyword_inputs([body], dictionary.category)
    item = Keyword(dictionary_id=dictionary.id, **body.model_dump())
    session.add(item)
    await session.flush()
    await _changed(session, dictionary, _Audit(current_user.id, "keyword.create", item.id,
                                               None, _kw_snap(item)))
    return _keyword_response(item)


@router.patch("/{dictionary_id}/keywords/{keyword_id}", response_model=KeywordResponse)
async def update_keyword(
    dictionary_id: UUID,
    keyword_id: UUID,
    body: KeywordPatch,
    session: Session,
    current_user: AdminUser,
) -> KeywordResponse:
    dictionary = await _dictionary(session, dictionary_id, current_user.tenant_id)
    item = await session.scalar(
        select(Keyword).where(Keyword.id == keyword_id, Keyword.dictionary_id == dictionary.id)
    )
    if item is None:
        raise HTTPException(status_code=404, detail="找不到詞條")
    updates = body.model_dump(exclude_unset=True)
    if any(value is None for key, value in updates.items() if key != "note"):
        raise HTTPException(status_code=422, detail="詞條必要欄位不可設為 null")
    projected = KeywordInput.model_validate(
        {
            "term": item.term,
            "match_type": item.match_type,
            "severity": item.severity,
            "action": item.action,
            "is_allowlist": item.is_allowlist,
            "note": item.note,
            **updates,
        }
    )
    await _validate_keyword_inputs([projected], dictionary.category)
    before = _kw_snap(item)
    for key, value in updates.items():
        setattr(item, key, value)
    await _changed(session, dictionary, _Audit(current_user.id, "keyword.update", item.id,
                                               before, _kw_snap(item)))
    return _keyword_response(item)


@router.delete("/{dictionary_id}/keywords/{keyword_id}", status_code=204)
async def delete_keyword(
    dictionary_id: UUID,
    keyword_id: UUID,
    session: Session,
    current_user: AdminUser,
) -> Response:
    dictionary = await _dictionary(session, dictionary_id, current_user.tenant_id)
    item = await session.scalar(
        select(Keyword).where(Keyword.id == keyword_id, Keyword.dictionary_id == dictionary.id)
    )
    if item is None:
        raise HTTPException(status_code=404, detail="找不到詞條")
    before = _kw_snap(item)
    await session.delete(item)
    await _changed(session, dictionary, _Audit(current_user.id, "keyword.delete", item.id,
                                               before, None))
    return Response(status_code=204)


@router.post("/{dictionary_id}/import", response_model=list[KeywordResponse])
async def import_keywords(
    dictionary_id: UUID,
    csv_text: Annotated[str, Body(media_type="text/csv")],
    session: Session,
    current_user: AdminUser,
) -> list[KeywordResponse]:
    dictionary = await _dictionary(session, dictionary_id, current_user.tenant_id)
    try:
        inputs = _parse_csv(csv_text)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    await _validate_keyword_inputs(inputs, dictionary.category)
    records = [Keyword(dictionary_id=dictionary.id, **item.model_dump()) for item in inputs]
    session.add_all(records)
    await session.flush()
    await _changed(session, dictionary, _Audit(
        current_user.id, "keyword.import", dictionary.id, None,
        {"count": len(records), "keywords": [_kw_snap(r) for r in records]},
        target_type="keyword_dictionary"))
    return [_keyword_response(item) for item in records]


@router.post("/test", response_model=DictionaryTestResponse)
async def test_dictionary(
    body: DictionaryTestRequest, session: Session, current_user: ReadUser
) -> DictionaryTestResponse:
    statement = (
        select(Keyword, KeywordDictionary.category)
        .join(KeywordDictionary, Keyword.dictionary_id == KeywordDictionary.id)
        .where(
            KeywordDictionary.tenant_id == current_user.tenant_id,
            KeywordDictionary.enabled.is_(True),
        )
    )
    if body.dictionary_ids:
        statement = statement.where(KeywordDictionary.id.in_(body.dictionary_ids))
    rows = (await session.execute(statement)).all()
    entries = [
        KeywordEntry(
            item.term, item.match_type, item.severity, item.action, item.is_allowlist, category
        )
        for item, category in rows
    ]
    return await evaluate_entries(body.text, entries)


async def evaluate_entries(text: str, entries: list[KeywordEntry]) -> DictionaryTestResponse:
    guard = KeywordGuard(entries=entries)
    await guard.load()
    ctx = GuardContext(
        request_id="dictionary-test",
        tenant_id="dictionary-test",
        user_id="dictionary-test",
        messages=[{"role": "user", "content": text}],
        original_text=text,
    )
    result = await guard.check(ctx, {})
    normalized, _ = squash(text)
    return DictionaryTestResponse(
        normalized_text=normalized,
        decision=result.action.value,
        matches=result.findings,
    )


async def _validate_keyword_inputs(items: list[KeywordInput], category: str) -> None:
    entries = [
        KeywordEntry(
            item.term,
            item.match_type,
            item.severity,
            item.action,
            item.is_allowlist,
            category,
        )
        for item in items
    ]
    try:
        await KeywordGuard(entries=entries).load()
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _parse_csv(content: str) -> list[KeywordInput]:
    try:
        reader = csv.DictReader(io.StringIO(content.removeprefix("\ufeff")))
        if not reader.fieldnames or "term" not in reader.fieldnames:
            raise ValueError("CSV 必須包含 term 欄位")
        return [
            KeywordInput(
                term=row.get("term", "").strip(),
                match_type=(row.get("match_type") or "exact").strip(),
                severity=int(row.get("severity") or 2),
                action=(row.get("action") or "block").strip(),
                is_allowlist=(row.get("is_allowlist") or "false").strip().casefold()
                in {"1", "true", "yes"},
                note=(row.get("note") or "").strip() or None,
            )
            for row in reader
        ]
    except (TypeError, ValueError) as error:
        raise ValueError(f"CSV 格式錯誤：{error}") from error


async def _dictionary(
    session: Session, dictionary_id: UUID, tenant_id: UUID
) -> KeywordDictionary:
    item = await session.scalar(
        select(KeywordDictionary).where(
            KeywordDictionary.id == dictionary_id, KeywordDictionary.tenant_id == tenant_id
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="找不到詞庫")
    return item


@dataclass(frozen=True)
class _Audit:
    """與詞庫變更同一交易寫入 audit_logs 的內容。"""

    actor_id: UUID
    action: str
    target_id: object
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    target_type: str = "keyword"


def _dict_snap(item: KeywordDictionary) -> dict[str, Any]:
    return {"id": item.id, "name": item.name, "category": item.category,
            "version": item.version}


def _kw_snap(item: Keyword) -> dict[str, Any]:
    return {"id": item.id, "term": item.term, "match_type": item.match_type,
            "severity": item.severity, "action": item.action,
            "is_allowlist": item.is_allowlist, "note": item.note}


async def _changed(session: Session, dictionary: KeywordDictionary, audit: _Audit) -> None:
    dictionary.version += 1
    await session.flush()
    await write_audit_log(session, actor_id=audit.actor_id, action=audit.action,
                          target_type=audit.target_type, target_id=audit.target_id,
                          before=audit.before, after=audit.after)
    await session.commit()
    await publish(DICT_CHANNEL)


def _dictionary_response(item: KeywordDictionary, count: int) -> DictionaryResponse:
    return DictionaryResponse(
        id=str(item.id), name=item.name, category=item.category, version=item.version,
        enabled=item.enabled, keyword_count=count
    )


def _keyword_response(item: Keyword) -> KeywordResponse:
    return KeywordResponse(
        id=str(item.id), term=item.term, match_type=item.match_type, severity=item.severity,
        action=item.action, is_allowlist=item.is_allowlist, note=item.note
    )
