"""Demo 路由開關、reset 範圍與流量比例測試。"""

from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any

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


@pytest.mark.asyncio
async def test_reset_only_deletes_event_data_and_updates_users() -> None:
    session = CaptureSession()

    counts = await _clear_demo_data(session)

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
    assert deleted == {"reviews", "review_tasks", "security_events", "guard_results", "requests"}
    assert updated == {"users"}
    assert counts == {
        "reviews": 2,
        "review_tasks": 2,
        "security_events": 2,
        "guard_results": 2,
        "requests": 2,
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
