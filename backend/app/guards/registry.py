"""Guard 自動探索、分組與啟動預載。"""

from __future__ import annotations

import importlib
import inspect
import logging
import pkgutil
from collections.abc import Iterable

import app.guards as guards_package
from app.guards.base import BaseGuard, Stage
from app.guards.dlp.keyword import KeywordGuard
from app.guards.input.history import HistoryGuard
from app.guards.input.injection_rules import InjectionRulesGuard
from app.guards.memory.write import MemoryWriteGuard
from app.guards.output.keyword import OutputKeywordGuard
from app.guards.retrieval.search import RetrievalSearchGuard
from app.guards.tool.policy import ToolPolicyGuard
from app.knowledge.ingest import injection_guard

__all__ = ["discover_guard_classes", "load_all_guards"]

logger = logging.getLogger(__name__)


def discover_guard_classes() -> tuple[type[BaseGuard], ...]:
    """探索 `app.guards` 下可具現化、且定義於各模組內的 Guard。"""
    discovered: dict[str, type[BaseGuard]] = {}
    modules = sorted(
        info.name
        for info in pkgutil.walk_packages(
            guards_package.__path__, prefix=f"{guards_package.__name__}."
        )
        if info.name != __name__
    )
    for module_name in modules:
        try:
            module = importlib.import_module(module_name)
        except Exception:
            logger.exception("無法匯入 Guard 模組，已略過：%s", module_name)
            continue
        for _, candidate in inspect.getmembers(module, inspect.isclass):
            if (
                candidate is not BaseGuard
                and issubclass(candidate, BaseGuard)
                and candidate.__module__ == module_name
                and not inspect.isabstract(candidate)
            ):
                discovered[candidate.name] = candidate
    return tuple(discovered[name] for name in sorted(discovered))


async def load_all_guards(
    guard_classes: Iterable[type[BaseGuard]] | None = None,
) -> dict[Stage, list[BaseGuard]]:
    """逐一預載 Guard；單一 Guard 失敗時記錄並略過。"""
    by_stage: dict[Stage, list[BaseGuard]] = {}
    classes = discover_guard_classes() if guard_classes is None else tuple(guard_classes)
    shared_keyword: KeywordGuard | None = None
    for guard_class in classes:
        try:
            if guard_class is KeywordGuard:
                shared_keyword = shared_keyword or KeywordGuard()
                guard: BaseGuard = shared_keyword
            elif guard_class is OutputKeywordGuard:
                shared_keyword = shared_keyword or KeywordGuard()
                guard = OutputKeywordGuard(shared_keyword)
            else:
                guard = guard_class()
            await guard.load()
        except Exception:
            logger.exception("Guard 載入失敗，已略過：%s", guard_class.__name__)
            continue
        by_stage.setdefault(guard.stage, []).append(guard)
    loaded = {guard.name: guard for group in by_stage.values() for guard in group}
    for input_guard in by_stage.get(Stage.INPUT, ()):
        rules = loaded.get("input.injection_rules")
        if isinstance(input_guard, HistoryGuard) and isinstance(rules, InjectionRulesGuard):
            input_guard.rules = rules
    for memory_guard in by_stage.get(Stage.MEMORY, ()):
        if isinstance(memory_guard, MemoryWriteGuard):
            memory_guard.pii = loaded.get("dlp.pii")
            memory_guard.injection = loaded.get("prompt.injection")
    for tool_guard in by_stage.get(Stage.TOOL, ()):
        if isinstance(tool_guard, ToolPolicyGuard):
            tool_guard.pii = loaded.get("dlp.pii")
    for retrieval in by_stage.get(Stage.RETRIEVAL, ()):
        if isinstance(retrieval, RetrievalSearchGuard):
            retrieval.injection = injection_guard(by_stage)
    return by_stage
