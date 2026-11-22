"""arq worker 設定；啟動時預載 Guard，所有評測工作共用。"""

from __future__ import annotations

from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.core.config import settings
from app.eval.runner import run_eval
from app.guards.registry import load_all_guards
from app.knowledge.ingest import ingest_job
from app.memory.maintenance import purge_expired_job


async def startup(ctx: dict[str, Any]) -> None:
    ctx["guards"] = await load_all_guards()


class WorkerSettings:
    functions = [run_eval, ingest_job]
    cron_jobs = [cron(purge_expired_job, minute=0)]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 1
    job_timeout = 60 * 60
