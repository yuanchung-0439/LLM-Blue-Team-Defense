from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """保留應用啟停鉤子；後續 Guard 任務會在此預載模型。"""
    app.state.guards = []
    yield


app = FastAPI(title="LLM Blue Team Defense", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """回報程序仍可接受 HTTP 請求。"""
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict[str, int]:
    """回報 lifespan 已載入的 Guard 數量。"""
    return {"guards_loaded": len(app.state.guards)}
