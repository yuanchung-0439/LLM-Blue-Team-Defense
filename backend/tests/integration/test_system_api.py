"""系統資訊端點的權限與 Ollama 狀態測試。"""

from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.deps import get_current_user
from app.db.models import User
from app.guards.output.moderation import ModerationConfig
from app.main import app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, role: str) -> Iterator[TestClient]:
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: User(role=role))
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        test_client.close()


@pytest.mark.parametrize("role", ["user"])
def test_system_info_requires_analyst(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def unexpected_get(*args: object, **kwargs: object) -> httpx.Response:
        pytest.fail("權限不足時不應探測 Ollama")

    monkeypatch.setattr(httpx.AsyncClient, "get", unexpected_get)
    assert client.get("/api/v1/system/info").status_code == 403


@pytest.mark.parametrize(("role", "reachable"), [("admin", False), ("analyst", True)])
def test_system_info_reports_models(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, reachable: bool
) -> None:
    monkeypatch.setattr(settings, "ollama_base_url", "http://ollama.example.test/")
    monkeypatch.setattr(settings, "default_model", "ollama/test-chat")
    monkeypatch.setattr(settings, "judge_model", "ollama/test-judge")

    async def fake_get(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        assert url == "http://ollama.example.test/api/tags"
        assert kwargs["timeout"] == 2.0
        request = httpx.Request("GET", url)
        if not reachable:
            raise httpx.ReadTimeout("測試逾時", request=request)
        return httpx.Response(
            200, request=request, json={"models": [{"name": "test-chat"}, {"model": "test-judge"}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    response = client.get("/api/v1/system/info")

    assert response.status_code == 200
    assert response.json() == {
        "version": app.version,
        "default_model": settings.default_model,
        "judge_model": settings.judge_model,
        "moderation_model": ModerationConfig().model,
        "guard_models_enabled": settings.guard_models_enabled,
        "ollama_reachable": reachable,
        "ollama_models": ["test-chat", "test-judge"] if reachable else [],
    }


@pytest.mark.parametrize("role", ["admin"])
def test_system_info_deduplicates_model_names(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 同一標籤可能對應多份本機清單項目，前端以名稱當 key，回傳前要去重。
    async def fake_get(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(200, request=httpx.Request("GET", url), json={"models": [
            {"name": "test-chat"}, {"name": "test-judge"}, {"name": "test-chat"},
        ]})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    assert client.get("/api/v1/system/info").json()["ollama_models"] == ["test-chat", "test-judge"]
