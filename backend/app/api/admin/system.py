"""系統版本、模型設定與 Ollama 狀態。"""

import asyncio
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import require_role
from app.db.models import User
from app.guards.output.moderation import ModerationConfig

router = APIRouter(prefix="/api/v1/system", tags=["system"])
SystemUser = Annotated[User, Depends(require_role("admin", "analyst"))]
_OLLAMA_TIMEOUT = 2.0


class SystemInfo(BaseModel):
    version: str
    default_model: str
    judge_model: str
    moderation_model: str
    guard_models_enabled: bool
    ollama_reachable: bool
    ollama_models: list[str]


@router.get("/info", response_model=SystemInfo)
async def system_info(request: Request, user: SystemUser) -> SystemInfo:
    models = await _ollama_models()
    return SystemInfo(
        version=request.app.version,
        default_model=settings.default_model,
        judge_model=settings.judge_model,
        moderation_model=ModerationConfig().model,
        guard_models_enabled=settings.guard_models_enabled,
        ollama_reachable=models is not None,
        ollama_models=models or [],
    )


async def _ollama_models() -> list[str] | None:
    url = f"{settings.ollama_base_url.rstrip('/')}/api/tags"
    try:
        async with httpx.AsyncClient() as client, asyncio.timeout(_OLLAMA_TIMEOUT):
            response = await client.get(url, timeout=_OLLAMA_TIMEOUT)
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError):
        return None

    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return None
    names: list[str] = []
    for model in models:
        if isinstance(model, dict):
            name = model.get("name") or model.get("model")
            if isinstance(name, str) and name and name not in names:
                names.append(name)
    return names
