from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import gateway
from app.core.config import settings
from app.guards.base import Stage
from app.guards.registry import load_all_guards


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """保留應用啟停鉤子；後續 Guard 任務會在此預載模型。"""
    app.state.guards = await load_all_guards()
    yield


app = FastAPI(title="LLM Blue Team Defense", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)
app.include_router(gateway.router)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """回報程序仍可接受 HTTP 請求。"""
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict[str, int]:
    """回報 lifespan 已載入的 Guard 數量。"""
    guards: dict[Stage, list[object]] = app.state.guards
    return {"guards_loaded": sum(len(group) for group in guards.values())}
