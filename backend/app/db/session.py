"""非同步資料庫 engine、session factory 與 FastAPI 依賴。"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

__all__ = ["async_session_factory", "engine", "get_session"]

engine = create_async_engine(settings.database_url, pool_pre_ping=True)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """提供每次請求獨立的 AsyncSession，離開依賴範圍時自動關閉。"""
    async with async_session_factory() as session:
        yield session
