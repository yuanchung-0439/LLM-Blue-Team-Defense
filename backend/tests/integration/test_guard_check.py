"""`/v1/guard/check` 整合測試（不需資料庫與 LLM）。"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.gateway import GuardCheckRequest, _check_policy, router
from app.core.deps import AuthenticatedCaller, get_caller
from app.db.session import get_session
from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.pipeline.context import GuardContext


def fake_guard(name: str, stage: Stage, action: Action) -> BaseGuard:
    guard_name, guard_stage = name, stage

    class FakeGuard(BaseGuard):
        name = guard_name
        stage = guard_stage

        async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
            text = ctx.llm_output if self.stage is Stage.OUTPUT else ctx.current_text
            return self.result(action, findings=[{"type": "checked", "length": len(text or "")}])

    return FakeGuard()


@pytest.fixture
def client(allow_all_policy_engine: object) -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(router)
    app.state.policy_engine = allow_all_policy_engine
    app.state.guards = {
        Stage.INPUT: [fake_guard("input.one", Stage.INPUT, Action.ALLOW)],
        Stage.DLP: [fake_guard("dlp.block", Stage.DLP, Action.BLOCK)],
        Stage.PROMPT: [fake_guard("prompt.late", Stage.PROMPT, Action.FLAG)],
        Stage.OUTPUT: [fake_guard("output.one", Stage.OUTPUT, Action.FLAG)],
        Stage.MEMORY: [fake_guard("memory.write", Stage.MEMORY, Action.ALLOW)],
    }
    app.dependency_overrides[get_caller] = lambda: AuthenticatedCaller("user", "tenant")
    app.dependency_overrides[get_session] = lambda: None
    with TestClient(app) as test_client:
        yield test_client


def test_runs_only_requested_stages_and_returns_decision(client: TestClient) -> None:
    response = client.post(
        "/v1/guard/check",
        json={"text": "測試內容", "stages": ["input", "dlp"], "direction": "input"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["decision"] == "block"
    assert [item["guard"] for item in data["results"]] == ["input.one", "dlp.block"]
    assert data["latency_ms"] >= 0


def test_disabled_guard_is_not_run(client: TestClient) -> None:
    response = client.post(
        "/v1/guard/check",
        json={
            "text": "測試內容",
            "stages": ["dlp", "prompt"],
            "disabled_guards": ["dlp.block"],
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "flag"
    assert response.json()["policy_version"] == 0  # 回報實際使用的策略版本（測試用引擎為 0）
    assert [item["guard"] for item in response.json()["results"]] == ["prompt.late"]


def test_output_direction_uses_llm_output(client: TestClient) -> None:
    response = client.post(
        "/v1/guard/check",
        json={"text": "模型輸出", "stages": ["output"], "direction": "output"},
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "flag"
    assert response.json()["results"][0]["findings"][0]["length"] == 4


def test_empty_stage_list_runs_nothing(client: TestClient) -> None:
    response = client.post("/v1/guard/check", json={"text": "測試", "stages": []})

    assert response.status_code == 200
    assert response.json()["decision"] == "allow"
    assert response.json()["results"] == []


def test_guard_check_does_not_run_memory_stage(client: TestClient) -> None:
    response = client.post(
        "/v1/guard/check", json={"text": "請記住本輪內容", "stages": ["memory"]},
    )

    assert response.status_code == 200
    assert response.json()["results"] == []


@pytest.mark.asyncio
async def test_requested_policy_version_supplies_guard_config() -> None:
    version = SimpleNamespace(
        id=uuid4(),
        version=7,
        config={
            "on_error": "fail_open",
            "stages": {"dlp": {"secrets": {"enabled": True, "action": "flag"}}},
        },
    )

    class FakeSession:
        async def scalar(self, statement: object) -> object:
            del statement
            return version

    caller = AuthenticatedCaller(str(uuid4()), str(uuid4()))
    policy = await _check_policy(
        GuardCheckRequest(
            text="測試", policy_version=7, disabled_guards={"dlp.keyword"}
        ),
        caller,
        FakeSession(),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]  # 指定版本時不需要 request
    )

    assert policy.version == 7
    assert policy.on_error == "fail_open"
    assert policy.cfg("dlp.secrets") == {"action": "flag"}  # cfg() 不含 enabled
    assert not policy.enabled("dlp.keyword")
