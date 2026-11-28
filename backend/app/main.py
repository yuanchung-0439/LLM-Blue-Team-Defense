from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.api import gateway, user_memories, user_reviews, user_tool_calls
from app.api.admin import (
    api_keys,
    audit_logs,
    auth,
    dashboard,
    demo,
    dictionaries,
    events,
    flywheel,
    knowledge,
    memories,
    playground,
    policies,
    reviews,
    stream,
    system,
    tool_calls,
)
from app.api.admin import eval as eval_api
from app.core.config import settings
from app.db.session import async_session_factory
from app.guards.base import Stage
from app.guards.registry import discover_guard_classes, load_all_guards
from app.guards.runtime.risk import RiskTracker
from app.policy.engine import PolicyEngine
from app.services.pubsub import ReloadSubscriber, guard_reloaders


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """啟動時預載全部 Guard（ADR-6）並訂閱熱更新頻道。"""
    app.state.guards = await load_all_guards()
    redis = Redis.from_url(settings.redis_url)
    app.state.policy_engine = PolicyEngine(redis, async_session_factory, discover_guard_classes())
    app.state.risk_tracker = (
        RiskTracker(redis, async_session_factory) if settings.risk_tracking_enabled else None
    )
    subscriber = ReloadSubscriber(guard_reloaders(app.state.guards))
    subscriber.start()
    app.state.reload_subscriber = subscriber
    try:
        yield
    finally:
        await subscriber.stop()
        await redis.aclose()


app = FastAPI(title="LLM Blue Team Defense", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After", "Content-Disposition"],
)
app.include_router(gateway.router)
app.include_router(user_reviews.router)
app.include_router(user_memories.router)
app.include_router(user_tool_calls.router)
for admin_router in (
    auth.router,
    api_keys.router,
    audit_logs.router,
    dictionaries.router,
    events.router,
    dashboard.router,
    eval_api.router,
    flywheel.router,
    knowledge.router,
    memories.router,
    playground.router,
    stream.router,
    tool_calls.router,
    system.router,
    policies.router,
    reviews.router,
    demo.router,  # DEMO_MODE=false 時為空 router
):
    app.include_router(admin_router)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """回報程序仍可接受 HTTP 請求。"""
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict[str, int]:
    """回報 lifespan 已載入的 Guard 數量。"""
    guards: dict[Stage, list[object]] = app.state.guards
    return {"guards_loaded": sum(len(group) for group in guards.values())}
