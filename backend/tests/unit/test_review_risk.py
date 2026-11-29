"""人工審查風險分級與策略相容性。"""
from typing import Any

import pytest

from app.guards.base import Action, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.pipeline.decision import Decision, aggregate
from app.policy.defaults import get_default
from app.policy.models import PolicySnapshot


@pytest.mark.parametrize(
    ("guard", "action", "score", "categories", "level", "suggestion"),
    [
        ("prompt.injection", Action.FLAG, 0.2, [], "high", "reject"),
        ("output.leak", Action.FLAG, 0.2, [], "high", "reject"),
        ("input.other", Action.FLAG, 0.85, [], "high", "approve"),
        ("input.other", Action.FLAG, 0.84, [], "medium", "approve"),
        ("output.moderation", Action.FLAG, 0.99, ["S6", "S7"], "low", "approve"),
        ("output.moderation", Action.FLAG, None, ["S6", "S8"], "medium", "approve"),
        ("output.moderation", Action.FLAG, None, [], "medium", "approve"),
        ("output.leak", Action.BLOCK, 1.0, [], "low", "approve"),
        ("input.other", Action.SANITIZE, 1.0, [], "low", "approve"),
        ("input.other", Action.ALLOW, 1.0, [], "low", "approve"),
    ],
)
def test_review_risk(
    guard: Any,
    action: Any,
    score: Any,
    categories: Any,
    level: Any,
    suggestion: Any,
) -> None:
    from app.review.risk import assess

    stage = Stage(guard.split(".")[0])
    result = GuardResult(
        guard=guard, stage=stage, action=action, score=score,
        reasons=["命中規則"], findings=[{"category": category} for category in categories],
    )
    ctx = GuardContext(
        request_id="req_test", tenant_id="tenant", user_id="user",
        messages=[], original_text="", results=[result],
    )
    decisions = (Decision(), aggregate([result])) if stage is Stage.OUTPUT else (
        aggregate([result]), Decision()
    )
    risk = assess(ctx, *decisions, get_default("balanced").review)
    assert (risk.level, risk.suggested_action) == (level, suggestion)


def test_review_policy_round_trip() -> None:
    balanced = PolicySnapshot.model_validate({"stages": {}})
    assert balanced.review.medium_mode == "post"
    assert not get_default("off").review.enabled
    strict = get_default("strict")
    assert strict.review.medium_mode == "hold"
    assert strict.review.high_score == 0.7
    assert PolicySnapshot.model_validate(strict.to_storage()).review == strict.review
