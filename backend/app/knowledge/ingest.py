"""切塊、遮罩與非同步向量化。"""

import logging
import re
from bisect import bisect_right
from collections.abc import Iterator, Sequence
from typing import Any
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import Document, DocumentChunk
from app.db.session import async_session_factory
from app.guards.base import BaseGuard, Stage
from app.guards.prompt.injection import PromptInjectionGuard
from app.memory.service import embedding
from app.schemas.knowledge import DocumentInput
from app.services.redaction import redact_document_chunk, redact_for_storage

logger = logging.getLogger(__name__)

CHUNK_FLAG = 0.5
INGEST_QUARANTINE = 0.9
SOURCE_TRUST = {"seed": 0.9, "manual": 0.8, "upload": 0.6}
_OVERLAP = 80
_MAX_CHARS = 600
_MIN_CHARS = 400
_SECTION = re.compile(r"\n[ \t]*\n|\n(?= {0,3}#{1,6}[ \t])")


def _chunk_ranges(text: str) -> Iterator[tuple[int, int]]:
    boundaries = [match.end() for match in _SECTION.finditer(text)]
    start = 0
    while start < len(text):
        end = min(start + _MAX_CHARS, len(text))
        if end < len(text):
            section = bisect_right(boundaries, end) - 1
            if section >= 0 and boundaries[section] >= start + _MIN_CHARS:
                end = boundaries[section]
        yield start, end
        if end == len(text):
            break
        start = end - _OVERLAP


def trust_score(source: str, chunks: Sequence[DocumentChunk]) -> float:
    """來源分數 × (1 − 0.5 × 被標記分塊比例) × (1 − 未標記分塊的最高注入分數)。

    被標記的分塊在檢索時會逐塊移除，只部分降低整份文件的信任；未標記分塊若分數偏高，
    代表整份文件可疑，按比例扣分。
    """
    flagged = sum(chunk.flagged for chunk in chunks)
    clean = [chunk.injection_score for chunk in chunks if not chunk.flagged]
    ratio = flagged / len(chunks) if chunks else 0.0
    return SOURCE_TRUST[source] * (1 - 0.5 * ratio) * (1 - max(clean, default=0.0))


def split_document(text: str) -> list[str]:
    """優先在段落或 Markdown 標題前切開，相鄰分塊重疊 80 字。"""
    return [text[start:end] for start, end in _chunk_ranges(text)]


async def _masked_text(text: str | None) -> str | None:
    return await redact_for_storage(text.replace("\x00", "") if text is not None else None)


async def prepare_document(
    session: AsyncSession,
    tenant_id: UUID,
    data: DocumentInput,
    username: str | None = None,
) -> Document:
    """先遮罩再寫入，佇列只傳遞文件 ID。"""
    document = Document(
        tenant_id=tenant_id, source=data.source,
        acl_roles=(
            [await _masked_text(role) or "" for role in data.acl_roles]
            if data.acl_roles is not None else None
        ),
        title=await _masked_text(data.title) or "",
        filename=await _masked_text(data.filename),
        tags=[await _masked_text(tag) or "" for tag in data.tags],
        created_by=await _masked_text(username),
    )
    session.add(document)
    await session.flush()

    content = data.content.replace("\x00", "")
    for index, (start, end) in enumerate(_chunk_ranges(content)):
        left, right = max(0, start - _OVERLAP), min(len(content), end + _OVERLAP)
        masked, count = await redact_document_chunk(content[left:right], start - left, end - left)
        session.add(DocumentChunk(
            document_id=document.id, index=index, content=masked, pii_masked=count,
        ))
    await session.flush()
    return document


def injection_guard(guards: dict[Stage, list[BaseGuard]]) -> PromptInjectionGuard | None:
    return next(
        (guard for guard in guards.get(Stage.PROMPT, ())
         if isinstance(guard, PromptInjectionGuard)),
        None,
    )


async def finish_document(
    session: AsyncSession, document: Document, injection: PromptInjectionGuard | None,
) -> None:
    """同一交易評分、向量化並更新狀態，失敗的文件不得參與檢索。"""
    chunks = (await session.scalars(select(DocumentChunk).where(
        DocumentChunk.document_id == document.id,
    ).order_by(DocumentChunk.index))).all()
    document.chunk_count = len(chunks)
    document.error = None
    try:
        if not chunks or not any(chunk.content.strip() for chunk in chunks):
            raise ValueError("文件內容為空")
        if injection is None and settings.guard_models_enabled:
            raise RuntimeError("未載入注入偵測 Guard")
        for chunk in chunks:
            chunk.injection_score = await injection.score_text(chunk.content) if injection else 0.0
            chunk.flagged = chunk.injection_score >= CHUNK_FLAG
            chunk.spans = (
                [{"start": 0, "end": len(chunk.content), "kind": "injection"}]
                if chunk.flagged else []
            )
        highest = max(chunk.injection_score for chunk in chunks)
        document.trust_score = trust_score(document.source, chunks)
        document.flagged_chunks = sum(chunk.flagged for chunk in chunks)
        vectors = [await embedding(chunk.content) for chunk in chunks]
        for chunk, vector in zip(chunks, vectors, strict=True):
            chunk.embedding = vector
        document.status = "quarantined" if highest >= INGEST_QUARANTINE else "ready"
    except Exception as exc:
        logger.warning("知識庫文件 %s 入庫失敗（%s）", document.id, type(exc).__name__)
        document.status = "failed"
        document.error = f"文件入庫失敗（{type(exc).__name__}）"


async def ingest_job(ctx: dict[str, Any], document_id: str) -> None:
    """鎖住處理中的文件，避免重試、刪除與入庫並行修改。"""
    async with async_session_factory() as session, session.begin():
        document = await session.scalar(select(Document).where(
            Document.id == UUID(document_id), Document.status == "processing",
        ).with_for_update())
        if document is not None:
            await finish_document(session, document, injection_guard(ctx.get("guards", {})))


async def enqueue_ingest(document_id: UUID) -> bool:
    try:
        redis = RedisSettings.from_dsn(settings.redis_url)
        redis.conn_retries = 0
        pool = await create_pool(redis)
        try:
            await pool.enqueue_job(
                "ingest_job", str(document_id), _job_id=f"knowledge:{document_id}",
            )
        finally:
            await pool.aclose()
    except (RedisError, OSError):
        logger.warning("知識庫佇列不可用，改為同步入庫")
        return False
    return True
