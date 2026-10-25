"""詞庫 API 純函式與即時比對測試。"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api.admin.dictionaries import (
    KeywordInput,
    _parse_csv,
    _validate_keyword_inputs,
    evaluate_entries,
)
from app.db.repos.keywords import KeywordEntry


def test_csv_import_parses_rows_and_defaults() -> None:
    rows = _parse_csv(
        "term,match_type,severity,action,is_allowlist,note\n"
        "天狼星計畫,exact,4,block,false,假專案\n"
        "公開說明,exact,1,allow,true,白名單\n"
    )

    assert rows[0].term == "天狼星計畫"
    assert rows[0].severity == 4
    assert rows[1].is_allowlist is True


def test_csv_import_rejects_missing_term() -> None:
    with pytest.raises(ValueError, match="term"):
        _parse_csv("match_type,severity\nexact,4\n")


@pytest.mark.asyncio
async def test_new_entry_is_immediately_found_with_normalized_text() -> None:
    response = await evaluate_entries(
        "進度：天 狼.星計畫",
        [KeywordEntry("天狼星計畫", "exact", 4, "block", False, "confidential")],
    )

    assert response.normalized_text == "進度天狼星計畫"
    assert response.decision == "block"
    assert response.matches[0]["term"] == "天狼星計畫"


@pytest.mark.asyncio
async def test_unsafe_regex_is_rejected_before_persisting() -> None:
    with pytest.raises(HTTPException) as error:
        await _validate_keyword_inputs(
            [KeywordInput(term=r"(a+)+$", match_type="regex")], "confidential"
        )

    assert error.value.status_code == 422
