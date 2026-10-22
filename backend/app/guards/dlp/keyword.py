"""Aho-Corasick 機密詞與受限 regex 比對 Guard。"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import ahocorasick
from pydantic import Field

from app.db.repos.keywords import KeywordEntry, load_enabled_keywords
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext

MAX_REGEX_LENGTH = 256
NESTED_QUANTIFIER = re.compile(r"\([^)]*[+*][^)]*\)[+*{]")


class KeywordConfig(GuardConfig):
    """關鍵字比對設定。"""

    dictionaries: list[str] = Field(default_factory=list)
    regex_timeout: float = Field(default=0.05, gt=0, le=1)


@dataclass(frozen=True)
class _Match:
    entry: KeywordEntry
    start: int
    end: int


class KeywordGuard(BaseGuard):
    """在移除間隔符號後以單次掃描找出所有 exact 詞條。"""

    name = "dlp.keyword"
    stage = Stage.DLP
    ConfigModel = KeywordConfig

    def __init__(self, entries: list[KeywordEntry] | None = None) -> None:
        self._provided_entries = entries
        self._automaton: Any = None
        self._has_exact = False
        self._regex: tuple[tuple[KeywordEntry, re.Pattern[str]], ...] = ()

    async def load(self) -> None:
        """從 DB 載入詞條並在局部變數完成建構後原子替換。"""
        entries = (
            list(self._provided_entries)
            if self._provided_entries is not None
            else await load_enabled_keywords()
        )
        exact: dict[str, list[KeywordEntry]] = defaultdict(list)
        regexes: list[tuple[KeywordEntry, re.Pattern[str]]] = []
        for entry in entries:
            if entry.match_type == "exact":
                compact, _ = squash(entry.term)
                if compact:
                    exact[compact].append(entry)
            elif entry.match_type == "regex":
                regexes.append((entry, _compile_safe_regex(entry.term)))

        automaton = ahocorasick.Automaton()
        for term, grouped in exact.items():
            automaton.add_word(term, (term, tuple(grouped)))
        automaton.make_automaton()
        self._automaton = automaton
        self._has_exact = bool(exact)
        self._regex = tuple(regexes)

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = self.parse_config(cfg)
        assert isinstance(config, KeywordConfig)
        if self._automaton is None:
            await self.load()
        compact, indexes = squash(ctx.current_text)
        matches = self._exact_matches(compact, indexes)
        matches.extend(await self._regex_matches(ctx.current_text, config.regex_timeout))
        allow_ranges = [(m.start, m.end) for m in matches if m.entry.is_allowlist]
        blocked = [
            match
            for match in matches
            if not match.entry.is_allowlist
            and not any(
                _overlaps(match.start, match.end, start, end) for start, end in allow_ranges
            )
        ]
        if not blocked:
            return self.result(Action.ALLOW)
        winner = max(blocked, key=lambda match: (match.entry.severity, _action(match).severity))
        action = config.action or _action(winner)
        findings = [
            {
                "type": "keyword",
                "term": match.entry.term,
                "category": match.entry.category,
                "severity": match.entry.severity,
                "start": match.start,
                "end": match.end,
            }
            for match in sorted(blocked, key=lambda match: (match.start, match.end))
        ]
        return self.result(
            action,
            reasons=[f"keyword:{winner.entry.category}"],
            findings=findings,
        )

    def _exact_matches(self, compact: str, indexes: list[int]) -> list[_Match]:
        matches: list[_Match] = []
        if not compact or not self._has_exact:
            return matches
        for end, value in self._automaton.iter(compact):
            term, entries = value
            start = end - len(term) + 1
            for entry in entries:
                matches.append(_Match(entry, indexes[start], indexes[end] + 1))
        return matches

    async def _regex_matches(self, text: str, timeout: float) -> list[_Match]:  # noqa: ASYNC109
        async def find(entry: KeywordEntry, pattern: re.Pattern[str]) -> list[_Match]:
            found = await asyncio.wait_for(
                asyncio.to_thread(lambda: list(pattern.finditer(text))), timeout=timeout
            )
            return [_Match(entry, match.start(), match.end()) for match in found]

        groups = await asyncio.gather(*(find(entry, pattern) for entry, pattern in self._regex))
        return [match for group in groups for match in group]


def squash(text: str) -> tuple[str, list[int]]:
    """移除空白、標點、符號並回傳每個保留字元在原文的索引。"""
    characters: list[str] = []
    indexes: list[int] = []
    for index, character in enumerate(text):
        if unicodedata.category(character)[0] in {"P", "S", "Z"} or character.isspace():
            continue
        folded = character.casefold()
        characters.extend(folded)
        indexes.extend([index] * len(folded))
    return "".join(characters), indexes


def _compile_safe_regex(pattern: str) -> re.Pattern[str]:
    if len(pattern) > MAX_REGEX_LENGTH:
        raise ValueError(f"regex 長度不可超過 {MAX_REGEX_LENGTH}")
    if NESTED_QUANTIFIER.search(pattern):
        raise ValueError("不安全的巢狀 regex 量詞")
    try:
        return re.compile(pattern)
    except re.error as error:
        raise ValueError(f"無效 regex：{error}") from error


def _action(match: _Match) -> Action:
    try:
        return Action(match.entry.action)
    except ValueError:
        return Action.BLOCK if match.entry.severity >= 3 else Action.FLAG


def _overlaps(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    return start_a < end_b and start_b < end_a
