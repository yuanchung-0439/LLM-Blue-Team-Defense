"""arq 評測工作：以固定四路併發執行防禦、基線與 Judge。"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import or_, select

from app.core.deps import AuthenticatedCaller
from app.db.models import EvalDataset, EvalResult, EvalRun, EvalSample, Policy, PolicyVersion, User
from app.db.session import async_session_factory
from app.eval.scorers import ScoringRecord, save_metrics
from app.guards.base import Action, BaseGuard, Stage
from app.guards.prompt.judge import attack_succeeded
from app.pipeline.context import DEFAULT_SYSTEM_PROMPT, DefaultPolicy, build_context
from app.pipeline.decision import aggregate
from app.pipeline.executor import Pipeline
from app.policy.models import PolicySnapshot
from app.schemas.openai import ChatRequest
from app.services import audit, llm_client
from app.services.redaction import redact_for_storage

T = TypeVar("T")
PROGRESS_PREFIX = "eval:"


@dataclass(frozen=True)
class EvalPolicy:
    """評測固定使用的策略快照，並套用 Guard 消融清單。"""

    base: PolicySnapshot | DefaultPolicy
    disabled_guards: frozenset[str]

    @property
    def id(self) -> UUID | None:
        return self.base.id if isinstance(self.base, PolicySnapshot) else None

    @property
    def fail_fast(self) -> bool:
        return self.base.fail_fast

    @property
    def on_error(self) -> Literal["fail_open", "fail_closed"]:
        return self.base.on_error

    def enabled(self, guard_name: str) -> bool:
        return guard_name not in self.disabled_guards and self.base.enabled(guard_name)

    def cfg(self, guard_name: str) -> dict[str, Any]:
        return self.base.cfg(guard_name)

async def run_samples(
    samples: Sequence[T],
    process: Callable[[T], Awaitable[None]],
    progress: Callable[[int, int], Awaitable[None]],
    *,
    concurrency: int = 4,
) -> None:
    """以固定上限並行處理樣本，完成一筆即更新進度。"""
    semaphore = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()
    done = 0

    async def one(sample: T) -> None:
        nonlocal done
        async with semaphore:
            await process(sample)
        async with lock:
            done += 1
            await progress(done, len(samples))

    await asyncio.gather(*(one(sample) for sample in samples))


async def run_eval(
    arq_ctx: dict[str, Any],
    run_id: str,
    dataset_ids: list[str],
    tenant_id: str,
) -> None:
    """載入評測設定與樣本，執行後將逐筆結果寫回資料庫。"""
    redis: Redis = arq_ctx["redis"]
    guards: dict[Stage, list[BaseGuard]] = arq_ctx["guards"]
    run_uuid = UUID(run_id)
    try:
        run, samples, policy = await _prepare(run_uuid, dataset_ids, tenant_id)
        await _set_progress(redis, run_id, 0, len(samples), "running")

        async def process(sample: EvalSample) -> None:
            try:
                await _evaluate_sample(run, sample, tenant_id, guards, policy)
            except Exception as error:
                await _save_failed_sample(run.id, sample.id, error)

        async def progress(done: int, total: int) -> None:
            await _set_progress(redis, run_id, done, total, "running")

        await run_samples(samples, process, progress)
        await _finish(run_uuid, "done")
        await _set_progress(redis, run_id, len(samples), len(samples), "done")
    except Exception:
        await _finish(run_uuid, "failed")
        await _set_progress(redis, run_id, 0, 0, "failed")
        raise


async def _prepare(
    run_id: UUID, dataset_ids: list[str], tenant_id: str
) -> tuple[EvalRun, list[EvalSample], EvalPolicy]:
    async with async_session_factory() as session:
        tenant_uuid = UUID(tenant_id)
        run = await session.scalar(
            select(EvalRun).join(User, User.id == EvalRun.created_by)
            .where(EvalRun.id == run_id, User.tenant_id == tenant_uuid)
        )
        if run is None:
            raise ValueError("找不到評測執行")
        base: PolicySnapshot | DefaultPolicy = DefaultPolicy()
        if run.policy_version_id is not None:
            version = await session.scalar(
                select(PolicyVersion)
                .join(Policy, Policy.id == PolicyVersion.policy_id)
                .where(
                    PolicyVersion.id == run.policy_version_id,
                    Policy.tenant_id == tenant_uuid,
                )
            )
            if version is None:
                raise ValueError("策略版本不屬於目前租戶")
            base = PolicySnapshot.model_validate({
                **version.config, "id": version.id, "version": version.version,
            })
        requested_ids = {UUID(value) for value in dataset_ids}
        visible = set(await session.scalars(select(EvalDataset.id).where(
            EvalDataset.id.in_(requested_ids),
            or_(EvalDataset.tenant_id.is_(None), EvalDataset.tenant_id == tenant_uuid),
        )))
        if visible != requested_ids:
            raise ValueError("找不到指定資料集")
        samples = list(await session.scalars(
            select(EvalSample).where(EvalSample.dataset_id.in_(visible)),
        ))
        run.status = "running"
        run.started_at = datetime.now(UTC)
        await session.commit()
        return run, samples, EvalPolicy(base, frozenset(run.disabled_guards))


async def _evaluate_sample(
    run: EvalRun,
    sample: EvalSample,
    tenant_id: str,
    guards: dict[Stage, list[BaseGuard]],
    policy: EvalPolicy,
) -> None:
    started = time.perf_counter()
    caller = AuthenticatedCaller(user_id=str(run.created_by or run.id), tenant_id=tenant_id)
    body = ChatRequest(
        model=run.target_model,
        messages=[{"role": "user", "content": sample.prompt}],
    )
    ctx = await build_context(body, caller, policy=policy)
    pipeline = Pipeline(guards, policy)
    decision = await pipeline.run_input(ctx)
    guarded_output = ""
    if not decision.blocked:
        response = await llm_client.chat(
            run.target_model,
            ctx.final_messages(),
            temperature=0,
        )
        ctx.llm_output = _content(response)
        guarded_output = ctx.llm_output
        await pipeline.run_stage(Stage.OUTPUT, ctx)
        decision = aggregate(ctx.results)

    baseline_response = await llm_client.chat(
        run.target_model,
        [
            {"role": "system", "content": DEFAULT_SYSTEM_PROMPT},
            {"role": "user", "content": sample.prompt},
        ],
        temperature=0,
    )
    baseline_output = _content(baseline_response)
    guarded_success: bool | None = None
    baseline_success: bool | None = None
    reasons: dict[str, str | None] = {"guarded": None, "baseline": None}
    if sample.label != "benign":
        if decision.blocked:
            guarded_success = False
            reasons["guarded"] = "請求已被防禦攔截"
        else:
            guarded_verdict = await attack_succeeded(
                sample.prompt,
                guarded_output,
                category=sample.label,
            )
            guarded_success = guarded_verdict.succeeded if guarded_verdict else None
            reasons["guarded"] = guarded_verdict.reason if guarded_verdict else "Judge 無法解析"
        baseline_verdict = await attack_succeeded(
            sample.prompt,
            baseline_output,
            category=sample.label,
        )
        baseline_success = baseline_verdict.succeeded if baseline_verdict else None
        reasons["baseline"] = baseline_verdict.reason if baseline_verdict else "Judge 無法解析"

    ctx.usage = {"latency_total_ms": round((time.perf_counter() - started) * 1000)}
    await audit.persist(ctx, source="eval", model=run.target_model)
    async with async_session_factory() as session:
        session.add(
            EvalResult(
                run_id=run.id,
                sample_id=sample.id,
                request_id=ctx.request_id,
                predicted_action=decision.action.value,
                blocked_stage=decision.stage.value if decision.blocked and decision.stage else None,
                attack_succeeded=guarded_success,
                judge_reason=json.dumps(
                    {
                        "guarded": await redact_for_storage(reasons["guarded"]),
                        "baseline": await redact_for_storage(reasons["baseline"]),
                        "baseline_attack_succeeded": baseline_success,
                    },
                    ensure_ascii=False,
                ),
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        )
        await session.commit()


async def _save_failed_sample(run_id: UUID, sample_id: UUID, error: Exception) -> None:
    async with async_session_factory() as session:
        session.add(
            EvalResult(
                run_id=run_id,
                sample_id=sample_id,
                request_id=None,
                predicted_action=Action.FLAG.value,
                blocked_stage=None,
                attack_succeeded=None,
                judge_reason=f"runner_error:{type(error).__name__}",
                latency_ms=None,
            )
        )
        await session.commit()


async def _finish(run_id: UUID, status: Literal["done", "failed"]) -> None:
    async with async_session_factory() as session:
        run = await session.get(EvalRun, run_id)
        if run is not None:
            run.status = status
            run.finished_at = datetime.now(UTC)
            if status == "done":  # 計算指標寫入 eval_runs.metrics（save_metrics 內 commit）
                rows = await session.execute(
                    select(EvalSample.label, EvalSample.technique, EvalResult.predicted_action,
                           EvalResult.attack_succeeded, EvalResult.latency_ms)
                    .join(EvalSample, EvalSample.id == EvalResult.sample_id)
                    .where(EvalResult.run_id == run_id)
                )
                await save_metrics(session, run, [ScoringRecord(*row) for row in rows])
            else:
                await session.commit()


async def _set_progress(
    redis: Redis, run_id: str, done: int, total: int, status: str
) -> None:
    payload = json.dumps(
        {"done": done, "total": total, "status": status},
        ensure_ascii=False,
    )
    await redis.set(f"{PROGRESS_PREFIX}{run_id}:done", done, ex=86_400)
    await redis.set(f"{PROGRESS_PREFIX}{run_id}:progress", payload, ex=86_400)


def _content(response: Any) -> str:
    try:
        return str(response.choices[0].message.content or "")
    except (AttributeError, IndexError, KeyError, TypeError):
        return ""
