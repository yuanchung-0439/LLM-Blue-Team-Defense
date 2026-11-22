"""載入預設租戶的診所展示知識庫。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.db.models import Tenant  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.guards.prompt.injection import PromptInjectionGuard  # noqa: E402
from app.knowledge.seed import seed_knowledge  # noqa: E402


async def main() -> int:
    guard = PromptInjectionGuard()
    async with async_session_factory() as session, session.begin():
        tenant_id = await session.scalar(select(Tenant.id).where(Tenant.name == "default"))
        if tenant_id is None:
            raise SystemExit("找不到 default 租戶，請先執行 scripts/seed.py")
        counts = await seed_knowledge(session, tenant_id, guard)
    print(counts)
    return int(bool(counts.get("failed")))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
