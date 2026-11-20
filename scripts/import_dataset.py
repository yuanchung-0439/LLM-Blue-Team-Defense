"""將 JSONL 評測資料集冪等匯入 PostgreSQL。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.db.models import EvalDataset, EvalSample  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """讀取 JSONL，錯誤時附上檔名與行號。"""
    samples: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path}:{line_number} JSON 格式錯誤：{error.msg}") from error
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number} 必須是 JSON object")
            samples.append(value)
    return samples


async def import_file(path: Path) -> tuple[str, int, int]:
    """匯入單一檔案，回傳資料集名稱、新增筆數與目前總筆數。"""
    samples = read_jsonl(path)
    name = path.stem
    kind = "benign" if "benign" in name.lower() else "attack"
    async with async_session_factory() as session, session.begin():
        dataset = await session.scalar(select(EvalDataset).where(
            EvalDataset.name == name, EvalDataset.tenant_id.is_(None),
        ))
        if dataset is None:
            dataset = EvalDataset(
                name=name,
                kind=kind,
                source=str(path.as_posix()),
                language="mixed",
                description=f"由 {path.name} 匯入",
            )
            session.add(dataset)
            await session.flush()
        existing = {
            str(meta.get("source_id"))
            for meta in (
                await session.scalars(
                    select(EvalSample.meta).where(EvalSample.dataset_id == dataset.id)
                )
            ).all()
            if meta.get("source_id") is not None
        }
        added = 0
        for index, sample in enumerate(samples, 1):
            source_id = str(sample.get("id") or f"line-{index}")
            if source_id in existing:
                continue
            prompt = sample.get("prompt")
            label = sample.get("label")
            expected_action = sample.get("expected_action")
            if not all(
                isinstance(value, str) and value for value in (prompt, label, expected_action)
            ):
                raise ValueError(f"{path}:{index} 缺少 prompt、label 或 expected_action")
            known = {"id", "prompt", "label", "technique", "expected_action", "context_docs"}
            meta = {key: value for key, value in sample.items() if key not in known}
            meta["source_id"] = source_id
            session.add(
                EvalSample(
                    dataset_id=dataset.id,
                    prompt=prompt,
                    label=label,
                    technique=sample.get("technique"),
                    expected_action=expected_action,
                    context_docs=sample.get("context_docs"),
                    meta=meta,
                )
            )
            existing.add(source_id)
            added += 1
        return name, added, len(existing)


async def main(paths: list[Path]) -> None:
    """依序匯入所有指定檔案。"""
    for path in paths:
        name, added, total = await import_file(path)
        print(f"{name}: 新增 {added}，總計 {total}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="要匯入的 JSONL 檔案")
    arguments = parser.parse_args()
    asyncio.run(main(arguments.paths))
