"""管理寫入操作會在同一交易寫入 `audit_logs`（真 PostgreSQL）。

只操作測試自建的策略 / 詞庫（名稱帶 `audit-` 前綴），結束時刪除，不影響 seed 資料與啟用中的策略。
"""

import asyncio
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.security import create_access_token
from app.main import app


def _query(sql: str, **params: Any) -> list[Any]:
    async def run() -> list[Any]:
        engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                result = await conn.execute(text(sql), params)
                return list(result.all()) if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _admin() -> tuple[str, str] | None:
    try:
        rows = _query("select id, tenant_id from users where username = 'admin'")
    except Exception:
        return None
    return (str(rows[0][0]), str(rows[0][1])) if rows else None


ADMIN = _admin()
pytestmark = pytest.mark.skipif(ADMIN is None, reason="需要已 seed 的本機 PostgreSQL")
TAG = f"audit-{uuid.uuid4().hex[:8]}"


def audit_count(target_id: str) -> int:
    return int(_query("select count(*) from audit_logs where target_id = :t", t=target_id)[0][0])


@pytest.fixture
def client() -> Iterator[TestClient]:
    assert ADMIN is not None
    token = create_access_token(subject=ADMIN[0], role="admin", tenant_id=ADMIN[1])
    try:
        with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as c:
            yield c
    finally:
        policy_ids = [str(r[0]) for r in _query("select id from policies where name like :n",
                                                n=f"{TAG}%")]
        version_ids = [str(r[0]) for r in _query(
            "select v.id from policy_versions v join policies p on p.id = v.policy_id "
            "where p.name like :n", n=f"{TAG}%")]
        dict_ids = [str(r[0]) for r in _query(
            "select id from keyword_dictionaries where name like :n", n=f"{TAG}%")]
        for target in policy_ids + version_ids + dict_ids:
            _query("delete from audit_logs where target_id = :t", t=target)
        _query("delete from policy_versions where policy_id in "
               "(select id from policies where name like :n)", n=f"{TAG}%")
        _query("delete from policies where name like :n", n=f"{TAG}%")
        _query("delete from keyword_dictionaries where name like :n", n=f"{TAG}%")


def test_policy_create_and_new_version_write_audit_logs(client: TestClient) -> None:
    r = client.post("/api/v1/policies", json={"name": f"{TAG}-policy", "description": "audit"})
    assert r.status_code == 201, r.text
    policy_id = r.json()["id"]
    assert audit_count(policy_id) == 1

    r = client.post(f"/api/v1/policies/{policy_id}/versions",
                    json={"fail_fast": True, "on_error": "fail_open", "stages": {}})
    assert r.status_code == 201, r.text
    version_id = r.json()["id"]
    (row,) = _query("select action, actor_id, after from audit_logs where target_id = :t",
                    t=version_id)
    assert row.action == "policy_version.create" and str(row.actor_id) == ADMIN[0]  # type: ignore[index]
    assert row.after["version"] == 1


def test_dictionary_and_keyword_changes_write_audit_logs(client: TestClient) -> None:
    r = client.post("/api/v1/dictionaries", json={"name": f"{TAG}-dict", "category": "custom"})
    assert r.status_code == 201, r.text
    dict_id = r.json()["id"]
    r = client.post(f"/api/v1/dictionaries/{dict_id}/keywords",
                    json={"term": "測試詞AUD", "match_type": "exact", "severity": 1,
                          "action": "flag"})
    assert r.status_code == 201, r.text
    keyword_id = r.json()["id"]
    assert client.delete(f"/api/v1/dictionaries/{dict_id}/keywords/{keyword_id}").status_code == 204

    actions = [r[0] for r in _query(
        "select action from audit_logs where target_id = :k order by created_at", k=keyword_id)]
    assert actions == ["keyword.create", "keyword.delete"]
    assert audit_count(dict_id) == 1  # dictionary.create


def test_active_policy_endpoint_matches_tenant(client: TestClient) -> None:
    assert ADMIN is not None
    data = client.get("/api/v1/policies/active").json()
    (row,) = _query(
        "select p.name, v.version from tenants t join policy_versions v "
        "on v.id = t.active_policy_version_id join policies p on p.id = v.policy_id "
        "where t.id = :t", t=ADMIN[1])
    assert (data["policy_name"], data["version"]) == (row.name, row.version)
