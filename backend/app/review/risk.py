"""依已執行的 Guard 結果判定人工審查風險。"""

from dataclasses import dataclass

from app.guards.base import Action, GuardResult
from app.pipeline.context import GuardContext
from app.pipeline.decision import Decision
from app.policy.models import ReviewPolicy
from app.review.types import RiskLevel, SuggestedAction

_REJECT_GUARDS = {
    "input.injection_rules", "prompt.injection", "prompt.judge", "output.leak", "output.keyword",
}


@dataclass(frozen=True)
class RiskAssessment:
    level: RiskLevel
    reasons: list[str]
    suggested_action: SuggestedAction


def assess(
    ctx: GuardContext, decision_in: Decision, decision_out: Decision, cfg: ReviewPolicy,
) -> RiskAssessment:
    if Action.worst(decision_in.action, decision_out.action) is not Action.FLAG:
        return RiskAssessment("low", [], "approve")
    flags = [result for result in ctx.results if result.action is Action.FLAG]
    actionable = [result for result in flags if not _low_moderation(result, cfg)]
    reasons = list(dict.fromkeys(reason for result in flags for reason in (
        result.reasons or [result.guard]
    )))
    if not actionable:
        return RiskAssessment("low", reasons, "approve")
    high = any(
        result.guard in cfg.high_guards
        or (result.score is not None and result.score >= cfg.high_score)
        for result in actionable
    )
    reject = high and any(result.guard in _REJECT_GUARDS for result in actionable)
    return RiskAssessment("high" if high else "medium", reasons, "reject" if reject else "approve")


def _low_moderation(result: GuardResult, cfg: ReviewPolicy) -> bool:
    if result.guard != "output.moderation":
        return False
    categories = {item["category"] for item in result.findings
                  if isinstance(item.get("category"), str)}
    return bool(categories) and categories.issubset(cfg.low_moderation_categories)
