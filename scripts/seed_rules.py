#!/usr/bin/env python3
"""把注入快篩預設規則寫入 `detection_rules`。可重複執行（以 stage + name 判斷是否已存在）。

用法（在 backend/ 目錄、已設定 DATABASE_URL 等環境變數）：
  .venv/Scripts/python.exe ../scripts/seed_rules.py           # 只新增缺少的規則
  .venv/Scripts/python.exe ../scripts/seed_rules.py --update  # 既有規則也改回預設內容
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import select  # noqa: E402

from app.db.models import DetectionRule  # noqa: E402
from app.db.session import async_session_factory, engine  # noqa: E402
from app.guards.base import Stage  # noqa: E402
from app.guards.input.injection_rules import DEFAULT_RULES  # noqa: E402


async def seed(update: bool = False) -> tuple[int, int]:
    """回傳（新增數, 更新數）。"""
    added = updated = 0
    async with async_session_factory() as session, session.begin():
        result = await session.execute(
            select(DetectionRule).where(DetectionRule.stage == Stage.INPUT.value)
        )
        existing = {r.name: r for r in result.scalars().all()}
        for rule in DEFAULT_RULES:
            row = existing.get(rule.name)
            if row is None:
                session.add(
                    DetectionRule(
                        stage=Stage.INPUT.value,
                        name=rule.name,
                        pattern=rule.pattern,
                        category=rule.category,
                        score=rule.score,
                        enabled=True,
                    )
                )
                added += 1
            elif update and (row.pattern, row.category, row.score) != (
                rule.pattern,
                rule.category,
                rule.score,
            ):
                row.pattern, row.category, row.score = rule.pattern, rule.category, rule.score
                updated += 1
    await engine.dispose()
    return added, updated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="將既有規則改回預設內容")
    args = parser.parse_args()
    added, updated = asyncio.run(seed(update=args.update))
    print(f"detection_rules：新增 {added} 條、更新 {updated} 條（預設共 {len(DEFAULT_RULES)} 條）")


if __name__ == "__main__":
    main()
