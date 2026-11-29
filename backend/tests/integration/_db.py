"""整合測試共用的資料庫前置檢查。"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def require_seeded_db(conn: AsyncConnection) -> None:
    """資料表未建立或缺少 default 租戶時略過，與其他整合測試「需要已 seed」的慣例一致。"""
    ready = await conn.scalar(text("SELECT to_regclass('public.tenants') IS NOT NULL"))
    if ready:
        ready = await conn.scalar(
            text("SELECT EXISTS (SELECT 1 FROM tenants WHERE name = 'default')")
        )
    if not ready:
        pytest.skip("需要已 migrate 並 seed 的 PostgreSQL")
