"""關鍵字 Guard 使用的唯讀資料存取。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Keyword, KeywordDictionary
from app.db.session import async_session_factory


@dataclass(frozen=True)
class KeywordEntry:
    """Guard 建構 automaton 所需的不可變詞條。"""

    term: str
    match_type: str
    severity: int
    action: str
    is_allowlist: bool
    category: str
    tenant_id: str | None = None


async def load_enabled_keywords(session: AsyncSession | None = None) -> list[KeywordEntry]:
    """載入所有啟用詞庫中的詞條。"""
    if session is not None:
        return await _load(session)
    async with async_session_factory() as owned_session:
        return await _load(owned_session)


async def _load(session: AsyncSession) -> list[KeywordEntry]:
    rows = (
        await session.execute(
            select(Keyword, KeywordDictionary.category, KeywordDictionary.tenant_id)
            .join(KeywordDictionary, Keyword.dictionary_id == KeywordDictionary.id)
            .where(KeywordDictionary.enabled.is_(True))
        )
    ).all()
    return [
        KeywordEntry(
            term=keyword.term,
            match_type=keyword.match_type,
            severity=keyword.severity,
            action=keyword.action,
            is_allowlist=keyword.is_allowlist,
            category=category,
            tenant_id=str(tenant_id),
        )
        for keyword, category, tenant_id in rows
    ]
