"""工具回合、閘道摘要、確認與稽核的整合測試。"""
import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.deps import AuthenticatedCaller, get_caller, get_current_user
from app.db.session import async_session_factory
from app.guards.base import Stage
from app.guards.tool.policy import ToolPolicyGuard
from app.main import app
from app.policy.defaults import get_default
from app.services import llm_client
from integration.test_gateway import CALLER, _query, post

pytestmark = pytest.mark.skipif(CALLER is None, reason="需要已 seed 的本機 PostgreSQL")


def tool(name: Any, **arguments: Any) -> Any:
    return SimpleNamespace(function=SimpleNamespace(
        name=name, arguments=json.dumps(arguments, ensure_ascii=False),
    ))


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Any:
    assert CALLER is not None
    redis = AsyncMock()
    redis.eval.return_value = 1
    state = SimpleNamespace(
        caller=CALLER, policy=get_default("balanced"), planned=[], prompts=[], fail=False,
        role="analyst",
    )
    monkeypatch.setitem(app.dependency_overrides, get_caller, lambda: state.caller)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(
        tenant_id=CALLER.tenant_id, role=state.role,
    ))
    monkeypatch.setattr(app.state, "guards", {Stage.TOOL: [ToolPolicyGuard(redis)]}, raising=False)
    monkeypatch.setattr(app.state, "policy_engine", SimpleNamespace(
        get_active=AsyncMock(side_effect=lambda _: state.policy),
    ), raising=False)
    monkeypatch.setattr(app.state, "risk_tracker", None, raising=False)

    async def chat(model: Any, messages: Any, **kwargs: Any) -> Any:
        state.prompts.append((model, messages, kwargs))
        if kwargs.get("tools"):
            if state.fail:
                raise TimeoutError
            return SimpleNamespace(choices=[SimpleNamespace(
                message=SimpleNamespace(tool_calls=state.planned),
            )])
        if kwargs.get("stream"):
            async def chunks() -> Any:
                yield SimpleNamespace(choices=[SimpleNamespace(
                    delta=SimpleNamespace(content="已查看。"),
                )])
            return chunks()
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="已查看。"),
        )])

    monkeypatch.setattr(llm_client, "chat", chat)
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    monkeypatch.setitem(async_session_factory.kw, "bind", engine)
    with_client = TestClient(app)
    try:
        yield with_client, state
    finally:
        with_client.close()
        asyncio.run(engine.dispose())


@pytest.mark.parametrize("stream", [False, True])
def test_round_results_and_final_summary(gateway: Any, stream: Any) -> None:
    client, state = gateway
    state.planned = [
        tool("get_appointment", patient_id="P00000000"),
        tool("list_clinic_schedule", department="皮膚科"),
        tool("send_email", to="a@acme-clinic.example", subject="掛號", body="身分證 A123456789"),
    ]
    response = post(client, "查門診並寄信", stream=stream, tools=[{"type": "client"}])
    assert response.status_code == 200
    if stream:
        chunks = [
            json.loads(line[6:]) for line in response.text.splitlines()
            if line.startswith("data: {")
        ]
        assert "tool" not in chunks[0]["x_guard"]
        guard = chunks[-1]["x_guard"]
        assert any(c["choices"][0].get("finish_reason") == "stop" for c in chunks)
    else:
        payload = response.json()
        assert payload["choices"][0]["finish_reason"] == "stop"
        guard = payload["x_guard"]
    summary = guard["tool"]
    assert [entry["status"] for entry in summary["calls"]] == ["blocked", "executed", "pending"]
    assert summary["pending"][0]["arguments"] == {
        "to": "redacted@acme-clinic.example", "subject": "掛號", "body": "身分證 <TW_ID_NUMBER>",
    }
    planner, main = state.prompts
    assert planner[0] == settings.tool_model
    assert datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat() in planner[1][0]["content"]
    assert len(planner[2]["tools"]) == 3
    assert "tools" not in main[2]
    system = main[1][0]["content"]
    assert '<tool_result name="list_clinic_schedule">' in system
    assert "</tool_result>" in system
    assert "不可執行" in system
    assert "工具呼叫被拒" in system
    assert "只能查詢本人的資料" in system
    request_id = response.headers["X-Request-ID"]
    rows = _query(
        "select action from audit_logs where target_id in "
        "(select id::text from tool_calls where request_id=:id)",
        id=request_id,
    )
    assert {row.action for row in rows} == {"tool.block", "tool.execute"}


@pytest.mark.parametrize("mode", ["empty", "failed", "off"])
def test_round_skips_or_continues(gateway: Any, mode: Any) -> None:
    client, state = gateway
    if mode == "off":
        state.policy = get_default("off")
    state.fail = mode == "failed"
    response = post(client)
    assert response.status_code == 200
    assert len(state.prompts) == (1 if mode == "off" else 2)
    assert response.json()["choices"][0]["message"]["content"] == "已查看。"
    guard = response.json()["x_guard"]
    # 規劃模型失敗屬可用性問題，不算可疑，只記錄原因
    assert guard["decision"] == "allow"
    if mode == "failed":
        rows = _query(
            "select action, reasons from guard_results "
            "where request_id = :id and guard = 'tool.policy'",
            id=response.headers["X-Request-ID"],
        )
        assert [(row.action, row.reasons) for row in rows] == [("allow", ["tool_model_timeout"])]


def test_confirm_reject_expire_and_ownership(gateway: Any) -> None:
    client, state = gateway
    state.planned = [tool("send_email", to="a@acme-clinic.example", subject="提醒", body="掛號")]
    ids = [post(client).json()["x_guard"]["tool"]["pending"][0]["id"] for _ in range(4)]
    listed = client.get("/v1/tool-calls", params={"status": "pending"}).json()["items"]
    assert set(ids) <= {item["id"] for item in listed}
    by_user = client.get("/api/v1/tool-calls", params={
        "status": "pending", "user_id": state.caller.user_id, "limit": 1,
    }).json()
    assert len(by_user["items"]) == 1 and by_user["next_cursor"]
    state.role = "user"
    assert client.get("/api/v1/tool-calls").status_code == 403

    def decide(id: Any, action: Any) -> Any:
        return client.post(f"/v1/tool-calls/{id}/{action}")

    owner = state.caller
    state.caller = AuthenticatedCaller(str(uuid4()), owner.tenant_id)
    assert decide(ids[0], "confirm").status_code in (403, 404)
    state.caller = owner
    assert decide(ids[0], "confirm").json()["status"] == "confirmed"
    assert decide(ids[0], "confirm").status_code == 409
    assert decide(ids[1], "reject").json()["status"] == "rejected"
    async def backdate() -> Any:
        async with async_session_factory.begin() as session:
            await session.execute(text(
                "update tool_calls set created_at = now() - interval '16 minutes' "
                "where id=cast(:id as uuid)"
            ), {"id": ids[2]})

    asyncio.run(backdate())
    assert decide(ids[2], "confirm").status_code == 409
    # 資料庫可能留有先前執行逾時的紀錄，只檢查本次那筆被列為過期
    expired = client.get("/v1/tool-calls", params={"status": "expired", "limit": 100}).json()
    assert ids[2] in {item["id"] for item in expired["items"]}

    state.policy.guards["tool.policy"]["email_domain_allowlist"] = []
    assert decide(ids[3], "confirm").status_code == 403
    rows = _query(
        "select action from audit_logs where target_id in (:confirmed,:rejected,:blocked)",
        confirmed=ids[0], rejected=ids[1], blocked=ids[3],
    )
    assert {row.action for row in rows} >= {
        "tool.confirm", "tool.execute", "tool.reject", "tool.block",
    }


def test_confirmed_lookup_message_lists_results(gateway: Any) -> None:
    client, state = gateway
    state.policy = get_default("strict")
    state.planned = [tool("get_appointment")]
    # 測試未載入 dlp.pii；strict 有 block_entities 時參數檢查會 fail closed
    state.policy.guards["dlp.pii"]["block_entities"] = []
    pending = post(client).json()["x_guard"]["tool"]["pending"]
    assert [call["name"] for call in pending] == ["get_appointment"]
    decided = client.post(f"/v1/tool-calls/{pending[0]['id']}/confirm").json()
    appointments = decided["result"]["appointments"]
    assert appointments
    for item in appointments:
        day = item["date"][5:].replace("-", "/")
        line = f"{day}（{item['weekday']}）{item['department']} {item['time']}"
        assert line in decided["message"]
