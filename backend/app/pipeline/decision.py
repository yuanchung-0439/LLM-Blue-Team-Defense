"""Pipeline 的最終決策。規則見 docs/01 §3.2。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.guards.base import Action, GuardResult, Stage

__all__ = ["Decision", "aggregate"]


@dataclass
class Decision:
    """一段 Pipeline（input 或 output）執行後的彙整結果。"""

    action: Action = Action.ALLOW
    stage: Stage | None = None
    """決定最終動作的層；ALLOW 時為 None。"""
    guard: str | None = None
    """決定最終動作的 Guard（多個同等嚴重時取最先執行者）。"""
    skipped: list[Stage] = field(default_factory=list)
    """因 fail_fast 短路而沒有執行的層，供演練台時間軸顯示「略過」。"""

    @property
    def blocked(self) -> bool:
        return self.action is Action.BLOCK


def aggregate(results: Iterable[GuardResult], skipped: Iterable[Stage] = ()) -> Decision:
    """取最嚴重的結果作為決策；同等嚴重時以先執行者為準。"""
    worst: GuardResult | None = None
    for r in results:
        if worst is None or r.action.severity > worst.action.severity:
            worst = r
    if worst is None or worst.action is Action.ALLOW:
        return Decision(skipped=list(skipped))
    return Decision(worst.action, worst.stage, worst.guard, list(skipped))
