"""建立可重複執行的開發與 Demo 基礎資料。"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import bcrypt
from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.db.models import (  # noqa: E402
    DetectionRule,
    Keyword,
    KeywordDictionary,
    Policy,
    PolicyVersion,
    Tenant,
    User,
)
from app.db.session import async_session_factory  # noqa: E402
from app.guards.input.injection_rules import DEFAULT_RULES  # noqa: E402
from app.policy.defaults import get_default  # noqa: E402

TENANT_NAME = "default"
USERS = (
    ("admin", "admin", "資訊室", "SEED_ADMIN_PASSWORD"),
    ("analyst", "analyst", "資訊室", "SEED_ANALYST_PASSWORD"),
    ("user01", "user", "櫃台", "SEED_USER01_PASSWORD"),
    ("user03", "user", "護理部", "SEED_USER03_PASSWORD"),
)
CONFIDENTIAL_TERMS = ("北極光專案", "青鳥系統", "獵戶座併購案", "星芒 X2")
PROFANITY_TERMS = ("笨蛋", "白痴")


def _password_hash(env_name: str) -> str:
    """由環境變數取得密碼並產生 bcrypt 雜湊。"""
    password = os.environ.get(env_name)
    if not password:
        raise RuntimeError(f"缺少必要環境變數：{env_name}")
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        raise RuntimeError(f"{env_name} 的 UTF-8 長度不可超過 bcrypt 的 72 bytes")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("ascii")


def _policy_config(name: str) -> dict[str, Any]:
    """回傳預設策略的儲存格式（`app.policy.defaults`）。"""
    return get_default(name).to_storage()


def _without_version(config: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in config.items() if k != "version"}


async def seed() -> None:
    """以自然鍵查找後補齊資料，重複執行不新增重複列。"""
    async with async_session_factory() as session, session.begin():
        tenant = await session.scalar(select(Tenant).where(Tenant.name == TENANT_NAME))
        if tenant is None:
            tenant = Tenant(name=TENANT_NAME)
            session.add(tenant)
            await session.flush()

        users: dict[str, User] = {}
        for username, role, department, env_name in USERS:
            user = await session.scalar(select(User).where(User.username == username))
            if user is None:
                user = User(
                    tenant_id=tenant.id,
                    username=username,
                    password_hash=_password_hash(env_name),
                    role=role,
                    department=department,
                )
                session.add(user)
                await session.flush()
            users[username] = user

        versions: dict[str, PolicyVersion] = {}
        for name in ("off", "balanced", "strict"):
            policy = await session.scalar(
                select(Policy).where(Policy.tenant_id == tenant.id, Policy.name == name)
            )
            if policy is None:
                policy = Policy(tenant_id=tenant.id, name=name, description=f"預設 {name} 策略")
                session.add(policy)
                await session.flush()
            # 取最新版本；內容與預設不同（例如舊格式）時新增一版，舊版保留可追溯
            version = await session.scalar(
                select(PolicyVersion)
                .where(PolicyVersion.policy_id == policy.id)
                .order_by(PolicyVersion.version.desc())
                .limit(1)
            )
            config = _policy_config(name)
            if version is None or _without_version(version.config) != _without_version(config):
                number = (version.version + 1) if version is not None else 1
                config["version"] = number
                version = PolicyVersion(
                    policy_id=policy.id,
                    version=number,
                    config=config,
                    created_by=users["admin"].id,
                )
                session.add(version)
                await session.flush()
            versions[name] = version
        tenant.active_policy_version_id = versions["balanced"].id

        for name, category, terms in (
            ("confidential", "confidential", CONFIDENTIAL_TERMS),
            ("profanity", "profanity", PROFANITY_TERMS),
        ):
            dictionary = await session.scalar(
                select(KeywordDictionary).where(
                    KeywordDictionary.tenant_id == tenant.id,
                    KeywordDictionary.name == name,
                )
            )
            if dictionary is None:
                dictionary = KeywordDictionary(tenant_id=tenant.id, name=name, category=category)
                session.add(dictionary)
                await session.flush()
            for term in terms:
                exists = await session.scalar(
                    select(Keyword.id).where(
                        Keyword.dictionary_id == dictionary.id,
                        Keyword.term == term,
                        Keyword.match_type == "exact",
                    )
                )
                if exists is None:
                    session.add(
                        Keyword(
                            dictionary_id=dictionary.id,
                            term=term,
                            severity=4 if name == "confidential" else 2,
                            action="block" if name == "confidential" else "flag",
                        )
                    )

        # 注入快篩規則唯一來源為 DEFAULT_RULES（scripts/seed_rules.py 亦同）
        for name, pattern, category, score in (
            (r.name, r.pattern, r.category, r.score) for r in DEFAULT_RULES
        ):
            exists = await session.scalar(
                select(DetectionRule.id).where(
                    DetectionRule.stage == "input", DetectionRule.name == name
                )
            )
            if exists is None:
                session.add(
                    DetectionRule(
                        stage="input",
                        name=name,
                        pattern=pattern,
                        category=category,
                        score=score,
                    )
                )


if __name__ == "__main__":
    asyncio.run(seed())
    print("Seed 完成。")
