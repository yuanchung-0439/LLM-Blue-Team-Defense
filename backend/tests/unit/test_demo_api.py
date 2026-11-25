"""Demo 路由開關、reset 範圍與流量比例測試。"""

from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.api.admin.demo import _clear_demo_data, build_router, choose_prompt


def test_demo_routes_only_exist_when_enabled() -> None:
    assert build_router(False).routes == []
    paths = {getattr(route, "path", None) for route in build_router(True).routes}
    assert paths == {
        "/api/v1/demo/reset",
        "/api/v1/demo/warmup",
        "/api/v1/demo/traffic",
        "/api/v1/demo/snapshots/{step_id}",
    }


class CaptureSession:
    def __init__(self) -> None:
        self.statements: list[Any] = []

    async def execute(self, statement: object) -> SimpleNamespace:
        self.statements.append(statement)
        return SimpleNamespace(rowcount=2)

    async def scalars(self, statement: object) -> SimpleNamespace:
        self.statements.append(statement)
        return SimpleNamespace(all=list)


@pytest.mark.asyncio
async def test_reset_deletes_demo_data_and_updates_users() -> None:
    session = CaptureSession()

    counts = await _clear_demo_data(session, uuid4(), uuid4())

    deleted = {
        statement.table.name
        for statement in session.statements
        if statement.__class__.__name__ == "Delete"
    }
    updated = {
        statement.table.name
        for statement in session.statements
        if statement.__class__.__name__ == "Update"
    }
    assert deleted == {
        "documents", "flywheel_candidates", "golden_datasets", "golden_items", "memories",
        "reviews", "review_tasks", "security_events", "guard_results", "requests", "tool_calls",
    }
    assert updated == {"users"}
    assert counts == {
        "documents": 2,
        "flywheel_candidates": 2,
        "golden_datasets": 2,
        "golden_items": 2,
        "memories": 0,
        "reviews": 2,
        "review_tasks": 2,
        "security_events": 2,
        "guard_results": 2,
        "requests": 2,
        "tool_calls": 2,
    }
    assert not deleted & {
        "tenants",
        "users",
        "policies",
        "policy_versions",
        "keyword_dictionaries",
        "keywords",
        "detection_rules",
        "eval_runs",
        "eval_results",
    }


def test_prompt_mix_is_approximately_ninety_ten() -> None:
    generator = random.Random(20261021)
    prompts = [choose_prompt(generator) for _ in range(10_000)]
    attack_count = sum(is_attack for _, is_attack in prompts)

    assert 900 <= attack_count <= 1_100
    assert all("天狼星計畫" not in prompt for prompt, _ in prompts)
