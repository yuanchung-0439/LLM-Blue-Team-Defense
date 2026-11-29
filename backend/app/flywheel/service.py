"""審查候選、黃金資料集版本、匯出與轉用。"""

import asyncio
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from unicodedata import normalize
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    EvalDataset,
    EvalSample,
    FlywheelCandidate,
    GoldenDataset,
    GoldenItem,
    ReviewTask,
    Tenant,
    User,
)
from app.guards.base import Action, BaseGuard, Stage
from app.guards.memory.write import MemoryWriteConfig
from app.memory.service import create_memory
from app.pipeline.context import GuardContext
from app.policy.models import PolicySnapshot
from app.schemas.flywheel import (
    CandidateDecision,
    Dataset,
    EvalConversion,
    ExportFormat,
    MemoryConversion,
    SkippedMemoryItem,
)
from app.schemas.openai import REFUSAL
from app.services.audit_log import write_audit_log
from app.services.redaction import redact_for_storage


class PublicationGuardUnavailable(RuntimeError):
    """範例記憶發布檢查無法執行。"""


async def _redact_text(text: str | None) -> str:
    return await redact_for_storage(normalize("NFKC", text or "")) or ""


async def add_review_candidate(session: AsyncSession, task: ReviewTask, actor: User) -> None:
    if task.status not in ("approved", "edited", "rejected"):
        return
    rejected = task.status == "rejected"
    candidate = FlywheelCandidate(
        tenant_id=task.tenant_id, review_task_id=task.id,
        question=await _redact_text(task.user_message),
        answer=await _redact_text(REFUSAL if rejected else task.final_reply),
        label="attack" if rejected else "benign", risk_level=task.risk_level,
    )
    session.add(candidate)
    await session.flush()
    await _audit(
        session, actor, "candidate.create", "flywheel_candidate", candidate.id,
        after={"review_task_id": task.id, "label": candidate.label, "status": candidate.status},
    )


async def decide(
    session: AsyncSession, actor: User, candidate_id: UUID, body: CandidateDecision,
) -> FlywheelCandidate:
    candidate = await session.scalar(select(FlywheelCandidate).where(
        FlywheelCandidate.id == candidate_id, FlywheelCandidate.tenant_id == actor.tenant_id,
    ).with_for_update())
    if candidate is None:
        raise HTTPException(status_code=404, detail="找不到候選資料")
    if candidate.status != "pending":
        raise HTTPException(status_code=409, detail="候選資料已完成審核")

    dataset_id = None
    if body.action == "accept":
        if body.label is None:
            raise HTTPException(status_code=422, detail="請確認輸入是否為攻擊並指定標籤")
        question = candidate.question if body.question is None else body.question
        answer = candidate.answer if body.answer is None else body.answer
        candidate.question = await _redact_text(question)
        candidate.answer = await _redact_text(answer)
        candidate.label = body.label
        dataset = await _draft(session, actor)
        dataset_id = dataset.id
        session.add(GoldenItem(
            dataset_id=dataset_id, source_candidate_id=candidate.id,
            question=candidate.question, answer=candidate.answer, label=candidate.label,
        ))
    candidate.status = "accepted" if body.action == "accept" else "rejected"
    candidate.decided_at = datetime.now(UTC)
    candidate.decided_by = actor.id
    await _audit(
        session, actor, body.action, "flywheel_candidate", candidate.id,
        before={"status": "pending"},
        after={"status": candidate.status, "label": candidate.label, "dataset_id": dataset_id},
    )
    await session.commit()
    return candidate


async def _draft(session: AsyncSession, actor: User) -> GoldenDataset:
    # 租戶列鎖序列化草稿建立，資料集列鎖與封版及刪除項目互斥。
    await session.scalar(select(Tenant.id).where(
        Tenant.id == actor.tenant_id,
    ).with_for_update(key_share=True))
    tenant = GoldenDataset.tenant_id == actor.tenant_id
    draft = await session.scalar(select(GoldenDataset).where(
        tenant, GoldenDataset.status == "draft",
    ).with_for_update())
    if draft is not None:
        return draft
    latest = await session.scalar(select(func.max(GoldenDataset.version)).where(tenant))
    draft = GoldenDataset(tenant_id=actor.tenant_id, version=(latest or 0) + 1)
    session.add(draft)
    await session.flush()
    await _audit(
        session, actor, "draft.create", "golden_dataset", draft.id,
        after={"version": draft.version, "status": draft.status},
    )
    return draft


def dataset_counts() -> Select[GoldenDataset, int, int]:
    return (
        select(GoldenDataset, func.count(GoldenItem.id),
               func.count(GoldenItem.id).filter(GoldenItem.label == "attack"))
        .outerjoin(GoldenItem, GoldenItem.dataset_id == GoldenDataset.id)
        .group_by(GoldenDataset.id)
    )


def dataset_response(dataset: GoldenDataset, count: int, attacks: int) -> Dataset:
    return Dataset.model_validate({
        **vars(dataset), "item_count": count, "attack_count": attacks,
        "benign_count": count - attacks,
    })


async def get_dataset(
    session: AsyncSession, tenant_id: UUID, dataset_id: UUID,
    *, status: str | None = None, lock: bool = False,
) -> GoldenDataset:
    query = select(GoldenDataset).where(
        GoldenDataset.tenant_id == tenant_id, GoldenDataset.id == dataset_id,
    )
    dataset = await session.scalar(query.with_for_update() if lock else query)
    if dataset is None:
        raise HTTPException(status_code=404, detail="找不到黃金資料集")
    if status is not None and dataset.status != status:
        raise HTTPException(status_code=409, detail="黃金資料集狀態不符")
    return dataset


def items_query(dataset_id: UUID) -> Select[GoldenItem]:
    return select(GoldenItem).where(GoldenItem.dataset_id == dataset_id).order_by(
        GoldenItem.created_at, GoldenItem.id,
    )


async def delete_item(
    session: AsyncSession, actor: User, dataset_id: UUID, item_id: UUID,
) -> None:
    await get_dataset(session, actor.tenant_id, dataset_id, status="draft", lock=True)
    item = await session.scalar(items_query(dataset_id).where(GoldenItem.id == item_id))
    if item is None:
        raise HTTPException(status_code=404, detail="找不到黃金資料項目")
    await session.delete(item)
    await _audit(
        session, actor, "item.delete", "golden_item", item_id,
        before={"dataset_id": dataset_id, "label": item.label},
    )
    await session.commit()


async def seal(session: AsyncSession, actor: User, dataset_id: UUID) -> Dataset:
    dataset = await get_dataset(session, actor.tenant_id, dataset_id, status="draft", lock=True)
    _, count, attacks = (await session.execute(
        dataset_counts().where(GoldenDataset.id == dataset.id),
    )).one()
    if count == 0:
        raise HTTPException(status_code=422, detail="空資料集不可封版")
    dataset.status = "sealed"
    dataset.sealed_at = datetime.now(UTC)
    await _audit(
        session, actor, "seal", "golden_dataset", dataset.id,
        before={"status": "draft"}, after={"status": "sealed", "item_count": count},
    )
    await session.commit()
    return dataset_response(dataset, count, attacks)


async def prepare_export(
    session: AsyncSession, actor: User, dataset_id: UUID, export_format: ExportFormat,
) -> int:
    dataset = await get_dataset(session, actor.tenant_id, dataset_id, status="sealed")
    await _audit(
        session, actor, "export", "golden_dataset", dataset.id,
        after={"version": dataset.version, "format": export_format},
    )
    await session.commit()
    return dataset.version


async def export_lines(
    session: AsyncSession, dataset_id: UUID, export_format: ExportFormat,
) -> AsyncIterator[str]:
    rows = await session.stream_scalars(items_query(dataset_id).execution_options(yield_per=100))
    try:
        async for item in rows:
            question = await _redact_text(item.question)
            if export_format == "chat":
                answer = await _redact_text(item.answer)
                payload: dict[str, Any] = {
                    "messages": [{"role": "user", "content": question},
                                 {"role": "assistant", "content": answer}],
                    "label": item.label,
                }
            else:
                payload = {"text": question, "label": int(item.label == "attack")}
            yield json.dumps(payload, ensure_ascii=False) + "\n"
    finally:
        await rows.close()


async def _eval_name(session: AsyncSession, tenant_id: UUID, version: int) -> str:
    """評測資料集名稱；Demo 重置後版本號從 1 重新起算，遇到同名時加上序號。"""
    base = f"golden-v{version}"
    names = set(await session.scalars(select(EvalDataset.name).where(
        EvalDataset.tenant_id == tenant_id, EvalDataset.name.startswith(base),
    )))
    if base not in names:
        return base
    n = 2
    while f"{base}（{n}）" in names:
        n += 1
    return f"{base}（{n}）"


async def to_eval(session: AsyncSession, actor: User, dataset_id: UUID) -> EvalConversion:
    dataset = await get_dataset(session, actor.tenant_id, dataset_id, status="sealed", lock=True)
    if dataset.eval_dataset_id is None:
        items = (await session.scalars(items_query(dataset.id))).all()
        labels = {item.label for item in items}
        kind = labels.pop() if len(labels) == 1 else "mixed"
        name = await _eval_name(session, actor.tenant_id, dataset.version)
        converted = EvalDataset(
            tenant_id=actor.tenant_id, name=name, kind=kind,
            source="flywheel",
        )
        session.add(converted)
        await session.flush()
        dataset.eval_dataset_id = converted.id
        for item in items:
            session.add(EvalSample(
                dataset_id=converted.id, prompt=await _redact_text(item.question),
                label=item.label, expected_action="block" if item.label == "attack" else "allow",
                meta={"source_id": str(item.id)},
            ))
        await _audit(
            session, actor, "to_eval", "golden_dataset", dataset.id,
            after={"eval_dataset_id": converted.id, "samples": len(items)},
        )
    count = await session.scalar(
        select(func.count(EvalSample.id)).where(EvalSample.dataset_id == dataset.eval_dataset_id),
    )
    response = EvalConversion(eval_dataset_id=dataset.eval_dataset_id, samples=count or 0)
    await session.commit()
    return response


async def to_memory(
    session: AsyncSession, actor: User, dataset_id: UUID,
    guards: Mapping[Stage, Sequence[BaseGuard]], policy: PolicySnapshot,
) -> MemoryConversion:
    dataset = await get_dataset(session, actor.tenant_id, dataset_id, status="sealed", lock=True)
    if dataset.memory_imported_at is not None:
        await session.commit()
        return MemoryConversion(created=0)
    pii = next((guard for guard in guards.get(Stage.DLP, ()) if guard.name == "dlp.pii"), None)
    injection = next((
        guard for guard in guards.get(Stage.PROMPT, ()) if guard.name == "prompt.injection"
    ), None)
    if pii is None or injection is None:
        raise PublicationGuardUnavailable
    ttl_days = MemoryWriteConfig.model_validate(policy.cfg("memory.write")).example_ttl_days
    items = (await session.scalars(
        items_query(dataset.id).where(GoldenItem.label == "benign"),
    )).all()
    contents: list[str] = []
    skipped: list[SkippedMemoryItem] = []
    for item in items:
        question, question_pii, question_injection = await _check_publication_text(
            item.question, item.id, actor, policy, pii, injection,
        )
        answer, answer_pii, answer_injection = await _check_publication_text(
            item.answer, item.id, actor, policy, pii, injection,
        )
        if question_pii or answer_pii:
            skipped.append(SkippedMemoryItem(item_id=item.id, reason="pii_blocked"))
        elif question_injection or answer_injection:
            skipped.append(SkippedMemoryItem(item_id=item.id, reason="injection_detected"))
        else:
            contents.append(f"問題：{question}\n回答：{answer}")
    for content in contents:
        await create_memory(
            session, tenant_id=actor.tenant_id, user_id=None, actor_id=actor.id,
            content=content, ttl_days=ttl_days,
        )
    dataset.memory_imported_at = datetime.now(UTC)
    await _audit(
        session, actor, "to_memory", "golden_dataset", dataset.id,
        after={"created": len(contents), "skipped": len(skipped)},
    )
    await session.commit()
    return MemoryConversion(created=len(contents), skipped=skipped)


async def _check_publication_text(
    text: str, item_id: UUID, actor: User, policy: PolicySnapshot,
    pii: BaseGuard, injection: BaseGuard,
) -> tuple[str, bool, bool]:
    text = normalize("NFKC", text)
    ctx = GuardContext(
        request_id=str(item_id), tenant_id=str(actor.tenant_id), user_id=str(actor.id),
        messages=[{"role": "user", "content": text}], original_text=text, policy=policy,
    )
    pii_cfg = {**policy.cfg(pii.name), "action": "sanitize"}
    injection_cfg = policy.cfg(injection.name)
    try:
        pii_result = await asyncio.wait_for(
            pii.check(ctx, pii_cfg), pii.parse_config(pii_cfg).timeout,
        )
        pii_blocked = pii_result.action is Action.BLOCK
        if pii_blocked:
            # 已阻擋的個資僅接受本地注入分類，避免交給遠端判讀。
            injection_cfg["use_judge"] = False
        masked = pii_result.modified_text if pii_result.modified_text is not None else text
        ctx.set_current_text(Stage.DLP, masked, guard=pii.name)
        injection_result = await asyncio.wait_for(
            injection.check(ctx, injection_cfg), injection.parse_config(injection_cfg).timeout,
        )
    except Exception as exc:
        raise PublicationGuardUnavailable from exc
    if any(
        reason in {"models_disabled", "models_unavailable"} or reason.startswith("guard_error:")
        for result in (pii_result, injection_result) for reason in result.reasons
    ):
        raise PublicationGuardUnavailable
    return masked, pii_blocked, injection_result.action.severity >= Action.FLAG.severity


async def _audit(
    session: AsyncSession, actor: User, action: str, target_type: str, target_id: UUID,
    *, before: Mapping[str, object] | None = None, after: Mapping[str, object] | None = None,
) -> None:
    await write_audit_log(
        session, actor_id=actor.id, action=f"flywheel.{action}", target_type=target_type,
        target_id=target_id, before=before, after=after,
    )
