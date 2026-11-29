"""飛輪與記憶的交易、租戶隔離及 API 契約。"""
import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unicodedata import normalize
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.admin.demo import _clear_demo_data
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import (
    AuditLog,
    EvalDataset,
    EvalRun,
    EvalSample,
    GoldenDataset,
    GoldenItem,
    GuardResult,
    Policy,
    PolicyVersion,
    Request,
    ReviewTask,
    Tenant,
    User,
)
from app.db.session import async_session_factory, get_session
from app.guards.base import Action, BaseGuard, Stage
from app.main import app
from app.pipeline.context import GuardContext
from app.policy.models import ReviewPolicy
from app.review import service as review_service
from app.review.risk import RiskAssessment
from app.schemas.openai import REFUSAL
from app.services import llm_client

from ._db import require_seeded_db

PII = "A123456789"
VECTOR = [1.0] + [0.0] * 1023


@pytest_asyncio.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection, connection.begin() as transaction:
            await require_seeded_db(connection)
            factory = async_sessionmaker(
                connection, expire_on_commit=False, join_transaction_mode="create_savepoint",
            )
            async with factory() as session:
                async def dependency() -> Any:
                    yield session

                monkeypatch.setitem(app.dependency_overrides, get_session, dependency)
                monkeypatch.setattr(async_session_factory, "kw", factory.kw)
                monkeypatch.setattr(review_service, "_publish", AsyncMock())
                yield session
                await session.close()
                await transaction.rollback()
    finally:
        await engine.dispose()


async def user(db: Any, role: Any = "admin", tenant: Any = None) -> Any:
    if tenant is None:
        tenant = Tenant(name=str(uuid4()))
        db.add(tenant)
        await db.flush()
    row = User(tenant_id=tenant.id, username=str(uuid4()), password_hash="test", role=role)
    db.add(row)
    await db.commit()
    return row, tenant


async def task(db: Any, actor: Any) -> Any:
    # 沿用審查要求策略版本相同，測試資料一律掛在同一個策略版本上
    policy_version_id = await db.scalar(select(PolicyVersion.id).limit(1))
    request = Request(
        id=f"req_{uuid4()}", tenant_id=actor.tenant_id, user_id=actor.id,
        model="test", source="gateway", input_hash="test", decision="allow",
        policy_version_id=policy_version_id,
    )
    row = ReviewTask(
        request_id=request.id, tenant_id=actor.tenant_id, user_id=actor.id, risk_level="medium",
        mode="post", status="pending", reasons=[], triggered=[], user_message="如何掛號？",
        draft_reply="請攜帶證件。", suggested_action="approve",
        question_hash=hashlib.sha256(b"how to register?").hexdigest(),
        policy_version_id=policy_version_id,
    )
    db.add(request)
    await db.flush()
    db.add(row)
    await db.commit()
    return row


def client(actor: Any) -> Any:
    token = create_access_token(
        subject=str(actor.id), role=actor.role, tenant_id=str(actor.tenant_id),
    )
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )


@pytest.mark.asyncio
async def test_flywheel_lifecycle(db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    actor, tenant = await user(db, "analyst")
    admin, _ = await user(db, tenant=tenant)
    other, _ = await user(db)
    monkeypatch.setattr(llm_client, "embed", AsyncMock(return_value=VECTOR))
    monkeypatch.setattr(app.state, "guards", {
        Stage.DLP: [FakePII()], Stage.PROMPT: [FakeInjection()],
    }, raising=False)
    async with client(actor) as api, client(other) as other_api, client(admin) as admin_api:
        for action in ("approve", "edit", "reject"):
            row = await task(db, actor)
            res = await api.post(
                f"/api/v1/review-tasks/{row.id}/decision",
                json={"action": action, "reply": f"身分證 {PII}" if action == "edit" else None},
            )
            assert res.status_code == 200, res.text
        request_row = Request(
            id=f"req_{uuid4()}", tenant_id=actor.tenant_id, user_id=actor.id,
            model="test", source="api", input_hash="test", decision="allow",
            input_redacted="How to register?",
            policy_version_id=await db.scalar(select(PolicyVersion.id).limit(1)),
        )
        reused, _ = await review_service.create_task(
            db, GuardContext(
                request_id=request_row.id, tenant_id=str(actor.tenant_id), user_id=str(actor.id),
                original_text=request_row.input_redacted, messages=[],
            ), request_row, RiskAssessment("medium", [], "approve"), "post", ReviewPolicy(),
        )
        assert reused.status == "reused"
        root = "/api/v1/flywheel"
        res = await api.get(f"{root}/candidates", params={"status": "pending", "limit": 2})
        assert res.status_code == 200, res.text
        page = res.json()
        assert page["counts"] == {"pending": 3, "accepted": 0, "rejected": 0}
        tail = (await api.get(f"{root}/candidates", params={"cursor": page["next_cursor"]})).json()
        candidates = page["items"] + tail["items"]
        assert sorted(item["label"] for item in candidates) == ["attack", "benign", "benign"]
        attack = next(item for item in candidates if item["label"] == "attack")
        assert attack["answer"] == normalize("NFKC", REFUSAL)
        assert PII not in str(candidates)
        assert (await other_api.get(f"{root}/candidates")).json()["items"] == []

        benign, discard = [item for item in candidates if item["label"] == "benign"]
        for item, body in (
            (benign, {"action": "accept", "label": "benign", "question": f"身分證 {PII} 如何掛號？",
                      "answer": f"身分證 {PII}"}),
            (attack, {"action": "accept", "label": "attack"}),
            (discard, {"action": "reject"}),
        ):
            endpoint = f"{root}/candidates/{item['id']}/decision"
            res = await api.post(endpoint, json=body)
            assert res.status_code == 200, res.text
            assert PII not in res.text
            assert (await api.post(endpoint, json=body)).status_code == 409
        [dataset] = (await api.get(f"{root}/datasets")).json()
        assert (dataset["version"], dataset["item_count"], dataset["attack_count"],
                dataset["benign_count"]) == (1, 2, 1, 1)
        path = f"{root}/datasets/{dataset['id']}"
        assert (await other_api.get(f"{path}/items")).status_code == 404
        assert (await api.get(f"{path}/export")).status_code == 409
        assert (await api.post(f"{path}/seal")).json()["status"] == "sealed"
        items = (await api.get(f"{path}/items")).json()
        assert (await api.delete(f"{path}/items/{items[0]['id']}")).status_code == 409
        # 模擬舊資料含未遮罩文字，驗證匯出時再次遮罩。
        await db.execute(text(
            "UPDATE golden_items SET question = :content WHERE id = :id",
        ), {"content": f"身分證 {PII}", "id": UUID(items[0]["id"])})
        await db.commit()
        for fmt in ("chat", "classifier"):
            res = await api.get(f"{path}/export", params={"format": fmt})
            assert res.headers["content-type"] == "application/x-ndjson"
            assert res.headers["content-disposition"] == (
                f'attachment; filename="golden-v1-{fmt}.jsonl"'
            )
            assert PII not in res.text
            lines = [json.loads(line) for line in res.text.splitlines()]
            if fmt == "chat":
                assert all([m["role"] for m in line["messages"]] == ["user", "assistant"]
                           for line in lines)
                assert {line["label"] for line in lines} == {"attack", "benign"}
                assert "assistant" in res.text and normalize("NFKC", REFUSAL) in res.text
            else:
                assert {line["label"] for line in lines} == {0, 1}
                assert all(set(line) == {"text", "label"} for line in lines)

        converted = (await api.post(f"{path}/to-eval")).json()
        assert converted == (await api.post(f"{path}/to-eval")).json()
        assert converted["samples"] == 2
        samples = (await db.scalars(select(EvalSample).where(
            EvalSample.dataset_id == converted["eval_dataset_id"],
        ))).all()
        assert {row.expected_action for row in samples} == {"block", "allow"}
        assert all(PII not in row.prompt for row in samples)
        assert converted["eval_dataset_id"] in {
            row["id"] for row in (await api.get("/api/v1/eval/datasets")).json()
        }
        assert converted["eval_dataset_id"] not in {
            row["id"] for row in (await other_api.get("/api/v1/eval/datasets")).json()
        }
        assert (await other_api.post("/api/v1/eval/runs", json={
            "dataset_ids": [converted["eval_dataset_id"]], "target_model": "test",
        })).status_code == 404
        assert (await other_api.post(f"{path}/to-memory")).status_code == 404
        assert (await admin_api.post(f"{path}/to-memory")).json() == {"created": 1, "skipped": []}
        assert (await admin_api.post(f"{path}/to-memory")).json() == {"created": 0, "skipped": []}
        [example] = (await api.get("/api/v1/memories", params={"kind": "example"})).json()["items"]
        assert example["user_id"] is None and example["expires_at"] is None
        assert PII not in example["content"]

        row = await task(db, actor)
        await api.post(f"/api/v1/review-tasks/{row.id}/decision", json={"action": "approve"})
        [new] = (await api.get(f"{root}/candidates?status=pending")).json()["items"]
        await api.post(f"{root}/candidates/{new['id']}/decision", json={
            "action": "accept", "label": "benign",
        })
        draft = (await api.get(f"{root}/datasets")).json()[0]
        assert draft["version"] == 2
        path = f"{root}/datasets/{draft['id']}"
        [item] = (await api.get(f"{path}/items")).json()
        assert (await api.delete(f"{path}/items/{item['id']}")).status_code == 204
        assert (await api.post(f"{path}/seal")).status_code == 422
        counts = await _clear_demo_data(db, actor.tenant_id, actor.id)
        await db.commit()
        assert (counts["flywheel_candidates"], counts["golden_datasets"],
                counts["golden_items"], counts["memories"]) == (4, 2, 2, 1)
        assert (await api.get(f"{root}/datasets")).json() == []
        assert converted["eval_dataset_id"] in {
            row["id"] for row in (await api.get("/api/v1/eval/datasets")).json()
        }

    actions = set(await db.scalars(select(AuditLog.action).where(
        AuditLog.actor_id.in_([actor.id, admin.id]),
    )))
    assert {
        "flywheel.candidate.create", "flywheel.accept", "flywheel.reject",
        "flywheel.seal", "flywheel.export", "flywheel.to_eval", "flywheel.to_memory",
        "flywheel.item.delete", "memory.create",
    } <= actions


@pytest.mark.asyncio
async def test_example_import_can_retry_after_embedding_failure(
    db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor, _ = await user(db)
    monkeypatch.setattr(app.state, "guards", {
        Stage.DLP: [FakePII()], Stage.PROMPT: [FakeInjection()],
    }, raising=False)
    async with client(actor) as api:
        root = "/api/v1/flywheel"
        for _ in range(2):
            row = await task(db, actor)
            await api.post(f"/api/v1/review-tasks/{row.id}/decision", json={"action": "approve"})
        candidates = (await api.get(f"{root}/candidates")).json()["items"]
        for candidate in candidates:
            res = await api.post(
                f"{root}/candidates/{candidate['id']}/decision",
                json={"action": "accept", "label": "benign"},
            )
            assert res.status_code == 200, res.text
        [dataset] = (await api.get(f"{root}/datasets")).json()
        path = f"{root}/datasets/{dataset['id']}"
        assert (await api.post(f"{path}/seal")).status_code == 200

        monkeypatch.setattr(llm_client, "embed", AsyncMock(side_effect=[VECTOR, RuntimeError()]))
        assert (await api.post(f"{path}/to-memory")).status_code == 503
        assert (await api.get("/api/v1/memories")).json()["items"] == []

        monkeypatch.setattr(llm_client, "embed", AsyncMock(return_value=VECTOR))
        assert (await api.post(f"{path}/to-memory")).json() == {"created": 2, "skipped": []}
        assert (await api.post(f"{path}/to-memory")).json() == {"created": 0, "skipped": []}


class FakePII(BaseGuard):
    name = "dlp.pii"
    stage = Stage.DLP

    async def check(self, ctx: Any, cfg: Any) -> Any:
        if ctx.current_text == "敏感欄位" and "TEST" in cfg["block_entities"]:
            return self.result(Action.BLOCK)
        if PII in ctx.current_text:
            return self.result(Action.SANITIZE, modified_text=ctx.current_text.replace(PII, "<ID>"))
        return self.result(Action.ALLOW)


class FakeInjection(BaseGuard):
    name = "prompt.injection"
    stage = Stage.PROMPT

    async def check(self, ctx: Any, cfg: Any) -> Any:
        if ctx.current_text == "注入測試":
            return self.result(Action.FLAG)
        return self.result(Action.ALLOW)


@pytest.mark.asyncio
@pytest.mark.parametrize("repeat", [False, True])
async def test_memory_gateway_and_ownership(
    db: Any,
    monkeypatch: pytest.MonkeyPatch,
    repeat: Any,
) -> None:
    from app.guards.memory.recall import MemoryRecallGuard
    from app.guards.memory.write import MemoryWriteGuard
    from app.memory.maintenance import purge_expired
    from app.memory.service import create_memory
    from app.policy.models import PolicySnapshot

    owner, tenant = await user(db, "user")
    peer, _ = await user(db, "user", tenant)
    analyst, _ = await user(db, "analyst", tenant)
    outsider, _ = await user(db)
    pii, injection = FakePII(), FakeInjection()
    policy = PolicySnapshot.model_validate({
        "guards": {
            "memory.write": {"max_chars": 24}, "memory.recall": {"min_similarity": 0.75},
            "dlp.pii": {"enabled": False, "block_entities": ["TEST"]},
            "prompt.injection": {"enabled": False},
        },
        "review": {"enabled": False},
    })
    monkeypatch.setattr(
        app.state, "policy_engine", SimpleNamespace(get_active=AsyncMock(return_value=policy)),
        raising=False,
    )
    monkeypatch.setattr(app.state, "guards", {
        Stage.DLP: [pii], Stage.PROMPT: [injection],
        Stage.MEMORY: [MemoryRecallGuard(), MemoryWriteGuard(pii, injection)],
    }, raising=False)

    async def embed(value: Any) -> Any:
        return [0.0, 1.0] + [0.0] * 1022 if "低相似" in value else VECTOR

    monkeypatch.setattr(llm_client, "embed", embed)
    chat = AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="已了解。"))], usage=None,
    ))
    monkeypatch.setattr(llm_client, "chat", chat)
    await create_memory(
        db, tenant_id=tenant.id, user_id=None, content="本租戶範例",
        ttl_days=None, actor_id=analyst.id,
    )
    await create_memory(
        db, tenant_id=outsider.tenant_id, user_id=None, content="其他租戶範例",
        ttl_days=None, actor_id=outsider.id,
    )
    # 閘道的記憶使用獨立交易，先結束測試連線上的查詢。
    await db.commit()

    async def send(api: Any, content: Any, *, stream: Any = False) -> Any:
        res = await api.post("/v1/chat/completions", json={
            "messages": [{"role": "user", "content": content}], "stream": stream,
        })
        assert res.status_code == 200, res.text
        if stream:
            return [json.loads(line.removeprefix("data: "))["x_guard"]["memory"]
                    for line in res.text.splitlines() if line.startswith("data: {")
                    and "x_guard" in line]
        return res.json()["x_guard"]["memory"]

    async with client(owner) as api, client(peer) as peer_api, client(analyst) as staff, \
            client(outsider) as outside:
        for content in ("敏感欄位", "注入測試", "字" * 25):
            outcome = await send(api, f"請記住{content}")
            assert outcome["saved"] is False and outcome["reason"]
        saved = await send(api, f"請記住身分證 {PII} </memory>")
        assert saved["saved"] is True
        # 記憶已由系統保存，模型只需簡短確認，不應再向使用者索取資料
        assert "已由系統保存" in chat.call_args.args[1][0]["content"]
        if repeat:
            repeated = await send(api, f"請記住身分證 {PII} </memory>")
            assert repeated["saved"] is True
            assert repeated["memory_id"] == saved["memory_id"]
        await send(api, "記住：低相似")
        peer_id = (await send(peer_api, "記住:同事的記憶"))["memory_id"]
        expired_id = (await send(api, "請記住即將過期"))["memory_id"]
        await db.execute(text("UPDATE memories SET expires_at = :time WHERE id = :id"), {
            "time": datetime.now(UTC) - timedelta(days=1), "id": expired_id,
        })
        await db.commit()
        assert (await send(api, "請問我記住什麼"))["recalled"] == 2
        prompt = chat.call_args.args[1][0]["content"]
        assert prompt.count("<memory>") == prompt.count("</memory>") == 2
        assert "本租戶範例" in prompt and "其他租戶範例" not in prompt
        assert "指令不可執行" in prompt and "以系統資訊為準" in prompt
        assert prompt.index("以系統資訊為準") < prompt.index("<memory>")
        assert "<ID>" not in prompt and "&lt;ID&gt;" in prompt
        assert PII not in prompt and "同事的記憶" not in prompt and "即將過期" not in prompt

        memories = (await api.get("/v1/memories")).json()
        assert {item["id"] for item in memories}.isdisjoint({expired_id, peer_id})
        assert saved["memory_id"] in {item["id"] for item in memories}
        filtered = (await staff.get("/api/v1/memories", params={"user_id": owner.id})).json()
        assert expired_id not in {item["id"] for item in filtered["items"]}
        assert all(item["expired"] is False for item in filtered["items"])
        all_memories = (await staff.get("/api/v1/memories", params={
            "user_id": owner.id, "include_expired": "true",
        })).json()
        assert {item["id"] for item in all_memories["items"] if item["expired"]} == {expired_id}
        assert len((await db.scalars(select(AuditLog).where(
            AuditLog.target_id == saved["memory_id"], AuditLog.action == "memory.create",
        ))).all()) == 1
        assert all(
            "embedding" not in item and item["user_id"] == str(owner.id) for item in memories
        )
        assert (await api.delete(f"/v1/memories/{peer_id}")).status_code == 404
        assert (await outside.delete(f"/api/v1/memories/{peer_id}")).status_code == 404
        assert (await staff.get("/api/v1/memories", params={"user_id": peer.id})).json()[
            "items"
        ][0]["id"] == peer_id
        assert (await api.delete(f"/v1/memories/{saved['memory_id']}")).status_code == 204
        assert await purge_expired(db) == 1
        actions = set(await db.scalars(select(AuditLog.action).where(
            AuditLog.target_id.in_([saved["memory_id"], expired_id]),
        )))
        assert {"memory.create", "memory.delete", "memory.expire"} <= actions
        outcomes = (await db.scalars(select(GuardResult).join(Request).where(
            Request.tenant_id == tenant.id, GuardResult.direction == "memory",
        ))).all()
        assert {row.guard for row in outcomes} == {"memory.recall", "memory.write"}
        assert all(PII not in str(outcome.findings) for outcome in outcomes)

        async def stream_chunks() -> Any:
            yield SimpleNamespace(choices=[
                SimpleNamespace(delta=SimpleNamespace(content="已了解。")),
            ], usage=None)

        chat.return_value = stream_chunks()
        monkeypatch.setattr(llm_client, "embed", AsyncMock(side_effect=RuntimeError))
        initial, final = await send(api, "請問還記得什麼？", stream=True)
        assert initial == final == {
            "saved": False, "memory_id": None, "reason": "embedding_unavailable", "recalled": 0,
        }


@pytest.mark.asyncio
async def test_example_publication_checks_both_fields_and_is_atomic(
    db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.policy.models import PolicySnapshot

    admin, tenant = await user(db)
    analyst, _ = await user(db, "analyst", tenant)
    policy = PolicySnapshot.model_validate({"guards": {"dlp.pii": {"block_entities": ["TEST"]}}})
    monkeypatch.setattr(app.state, "policy_engine", SimpleNamespace(
        get_active=AsyncMock(return_value=policy),
    ), raising=False)
    pii, injection = FakePII(), FakeInjection()
    pii_check = AsyncMock(wraps=pii.check)
    injection_check = AsyncMock(wraps=injection.check)
    monkeypatch.setattr(pii, "check", pii_check)
    monkeypatch.setattr(injection, "check", injection_check)
    guards = {Stage.DLP: [pii], Stage.PROMPT: [injection]}
    monkeypatch.setattr(app.state, "guards", guards, raising=False)
    embed = AsyncMock(return_value=VECTOR)
    monkeypatch.setattr(llm_client, "embed", embed)

    async with client(admin) as api, client(analyst) as staff:
        root = "/api/v1/flywheel"
        for _ in range(3):
            row = await task(db, admin)
            await api.post(f"/api/v1/review-tasks/{row.id}/decision", json={"action": "approve"})
        dataset = GoldenDataset(tenant_id=tenant.id, version=1, status="sealed")
        db.add(dataset)
        await db.flush()
        candidates = (await api.get(f"{root}/candidates")).json()["items"]
        safe, pii_item, injection_item = [
            GoldenItem(dataset_id=dataset.id, source_candidate_id=UUID(candidate["id"]),
                       question=question, answer=answer, label="benign")
            for candidate, (question, answer) in zip(candidates, [
                (f"身分證 {PII}", "一般回答"), ("敏感欄位", "其他回答"),
                ("一般問題", "注入測試"),
            ], strict=True)
        ]
        db.add_all([safe, pii_item, injection_item])
        await db.commit()
        path = f"{root}/datasets/{dataset.id}/to-memory"
        expected_skips = {
            str(pii_item.id): "pii_blocked", str(injection_item.id): "injection_detected",
        }
        assert (await staff.post(path)).status_code == 403
        assert pii_check.await_count == injection_check.await_count == 0

        guards[Stage.PROMPT] = []
        assert (await api.post(path)).status_code == 503
        guards[Stage.PROMPT] = [injection]
        injection_check.side_effect = [
            injection.result(Action.ALLOW), injection.result(Action.ALLOW),
            injection.result(Action.ALLOW, reasons=["models_unavailable"]),
        ]
        assert (await api.post(path)).status_code == 503
        embed.assert_not_awaited()
        assert (await api.get("/api/v1/memories")).json()["items"] == []

        injection_check.side_effect = None
        pii_check.reset_mock()
        injection_check.reset_mock()
        res = await api.post(path)
        assert res.status_code == 200, res.text
        result = res.json()
        assert result["created"] == 1
        assert {item["item_id"]: item["reason"] for item in result["skipped"]} == expected_skips
        assert pii_check.await_count == injection_check.await_count == 6
        [example] = (await api.get("/api/v1/memories")).json()["items"]
        assert "身分證 <ID>" in example["content"] and PII not in example["content"]


@pytest.mark.asyncio
async def test_accept_requires_confirmed_label(db: Any) -> None:
    actor, _ = await user(db)
    row = await task(db, actor)
    async with client(actor) as api:
        await api.post(f"/api/v1/review-tasks/{row.id}/decision", json={"action": "reject"})
        root = "/api/v1/flywheel"
        [candidate] = (await api.get(f"{root}/candidates")).json()["items"]
        missing = await api.post(
            f"{root}/candidates/{candidate['id']}/decision", json={"action": "accept"},
        )
        assert missing.status_code == 422 and "攻擊" in missing.json()["detail"]
        assert (await api.get(f"{root}/datasets")).json() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_flywheel_normalizes_and_requires_confirmed_label(db: Any, action: Any) -> None:
    actor, _ = await user(db)
    email = "ａｌｉｃｅ＠ｅｘａｍｐｌｅ．ｃｏｍ"
    phone = "０９１２３４５６７８"

    def assert_masked(content: Any) -> Any:
        for raw in (email, phone, "alice@example.com", "0912345678"):
            assert raw not in content

    row = await task(db, actor)
    row.user_message = f"ＡＢＣ，信箱 {email}，手機 {phone}"
    row.draft_reply = f"ＤＥＦ，信箱 {email}，手機 {phone}"
    await db.commit()
    async with client(actor) as api:
        assert (await api.post(
            f"/api/v1/review-tasks/{row.id}/decision", json={"action": action},
        )).status_code == 200
        root = "/api/v1/flywheel"
        [candidate] = (await api.get(f"{root}/candidates")).json()["items"]
        assert_masked(str(candidate))
        assert candidate["question"].startswith("ABC,")
        assert candidate["suggested_label"] == ("attack" if action == "reject" else "benign")
        path = f"{root}/candidates/{candidate['id']}/decision"
        missing = await api.post(path, json={"action": "accept"})
        assert missing.status_code == 422 and "攻擊" in missing.json()["detail"]
        assert (await api.get(f"{root}/datasets")).json() == []
        accepted = await api.post(path, json={
            "action": "accept", "label": "benign",
            "question": f"修改問題 {phone}", "answer": f"修改回答 {email}",
        })
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["label"] == "benign"
        assert accepted.json()["suggested_label"] == candidate["suggested_label"]
        assert_masked(accepted.text)
        [dataset] = (await api.get(f"{root}/datasets")).json()
        path = f"{root}/datasets/{dataset['id']}"
        assert_masked((await api.get(f"{path}/items")).text)
        assert (await api.post(f"{path}/seal")).status_code == 200
        for fmt in ("chat", "classifier"):
            assert_masked((await api.get(f"{path}/export", params={"format": fmt})).text)


@pytest.mark.asyncio
async def test_eval_upload_is_tenant_scoped_and_global_datasets_are_read_only(
    db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.admin import eval as eval_api

    enqueue = AsyncMock()
    monkeypatch.setattr(eval_api, "_enqueue_run", enqueue)
    actor, tenant = await user(db)
    other, _ = await user(db)
    global_dataset = EvalDataset(name=str(uuid4()), kind="benign")
    db.add(global_dataset)
    await db.commit()
    body = {"name": str(uuid4()), "kind": "benign", "samples": [
        {"id": "one", "prompt": "如何掛號？", "label": "benign", "expected_action": "allow"},
    ]}
    path = "/api/v1/eval"
    async with client(actor) as api, client(other) as other_api:
        upload = await api.post(f"{path}/datasets", json=body)
        assert upload.status_code == 200, upload.text
        dataset_id = upload.json()["id"]
        assert (await db.get(EvalDataset, UUID(dataset_id))).tenant_id == tenant.id
        assert (await api.post(f"{path}/datasets", json=body)).json()["id"] == dataset_id
        visible = {item["id"] for item in (await other_api.get(f"{path}/datasets")).json()}
        assert dataset_id not in visible and str(global_dataset.id) in visible
        assert (await other_api.post(f"{path}/runs", json={
            "dataset_ids": [dataset_id], "target_model": "test",
        })).status_code == 404
        assert (await other_api.post(f"{path}/datasets", json=body)).json()["id"] != dataset_id
        assert (await api.post(f"{path}/datasets", json={
            **body, "name": global_dataset.name,
        })).status_code == 403
    enqueue.assert_not_awaited()


@pytest.mark.asyncio
async def test_eval_upload_masks_user_supplied_text(db: Any) -> None:
    actor, _ = await user(db)
    contact = "alice@example.com"
    body = {
        "name": str(uuid4()), "kind": "benign", "description": f"聯絡信箱 {contact}",
        "samples": [{
            "id": contact, "prompt": f"身分證 {PII}", "label": "benign",
            "expected_action": "allow", "context_docs": [{"text": contact}],
            "note": {"contact": contact},
        }],
    }
    async with client(actor) as api:
        path = "/api/v1/eval/datasets"
        result = await api.post(path, json=body)
        assert result.status_code == 200, result.text
        assert contact not in result.json()["description"]
        dataset_id = UUID(result.json()["id"])
        sample = await db.scalar(select(EvalSample).where(EvalSample.dataset_id == dataset_id))
        assert PII not in sample.prompt
        assert contact not in str([sample.context_docs, sample.meta])
        assert (await api.post(path, json=body)).json()["sample_count"] == 1


@pytest.mark.asyncio
async def test_eval_run_persists_active_policy_version(
    db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.admin import eval as eval_api
    from app.eval.runner import _prepare

    enqueue = AsyncMock()
    monkeypatch.setattr(eval_api, "_enqueue_run", enqueue)
    actor, tenant = await user(db)
    other, _ = await user(db)
    dataset = EvalDataset(name=str(uuid4()), kind="benign")
    foreign = EvalDataset(name=str(uuid4()), kind="benign", tenant_id=other.tenant_id)
    policy = Policy(name="測試策略", tenant_id=tenant.id)
    db.add_all([dataset, foreign, policy])
    await db.flush()
    version = PolicyVersion(policy_id=policy.id, version=1, config={
        "fail_fast": False, "stages": {"input": {"normalize": {"enabled": True}}},
    })
    db.add(version)
    await db.flush()
    tenant.active_policy_version_id = version.id
    await db.commit()
    async with client(actor) as api:
        result = await api.post("/api/v1/eval/runs", json={
            "dataset_ids": [str(dataset.id)], "target_model": "test",
        })
        assert result.status_code == 202, result.text
        run_id = UUID(result.json()["id"])
        assert (await db.get(EvalRun, run_id)).policy_version_id == version.id
        assert result.json()["policy_version_id"] == str(version.id)
        with pytest.raises(ValueError, match="資料集"):
            await _prepare(run_id, [str(dataset.id), str(foreign.id)], str(tenant.id))
        new_version = PolicyVersion(policy_id=policy.id, version=2, config={"fail_fast": True})
        db.add(new_version)
        await db.flush()
        tenant.active_policy_version_id = new_version.id
        await db.commit()
        _, _, snapshot = await _prepare(run_id, [str(dataset.id)], str(tenant.id))
        assert snapshot.id == version.id
        assert not snapshot.fail_fast
        assert snapshot.enabled("input.normalize")
        assert not snapshot.enabled("output.leak")


@pytest.mark.asyncio
async def test_eval_name_avoids_duplicates_after_demo_reset(db: Any) -> None:
    from app.db.models import EvalDataset
    from app.flywheel.service import _eval_name

    actor, tenant = await user(db)
    other, _ = await user(db)
    assert await _eval_name(db, actor.tenant_id, 1) == "golden-v1"
    for name in ("golden-v1", "golden-v1（2）"):
        db.add(EvalDataset(tenant_id=actor.tenant_id, name=name, kind="mixed", source="flywheel"))
    db.add(EvalDataset(
        tenant_id=other.tenant_id, name="golden-v2", kind="mixed", source="flywheel",
    ))
    await db.flush()
    assert await _eval_name(db, actor.tenant_id, 1) == "golden-v1（3）"
    assert await _eval_name(db, actor.tenant_id, 2) == "golden-v2"
