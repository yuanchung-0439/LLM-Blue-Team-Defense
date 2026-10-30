"""Policies API 的策略驗證、diff 與 Guard schema 測試。"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api.admin.policies import diff_configs, guard_schemas, validate_policy_config


def test_invalid_policy_points_to_guard_field() -> None:
    with pytest.raises(HTTPException) as error:
        validate_policy_config(
            {
                "stages": {
                    "dlp": {
                        "pii": {"enabled": True, "threshold": 2.0},
                    }
                }
            },
            version=1,
            name="invalid",
        )

    assert error.value.status_code == 422
    assert "dlp.pii" in str(error.value.detail)
    assert "threshold" in str(error.value.detail)


def test_unknown_guard_is_rejected() -> None:
    with pytest.raises(HTTPException) as error:
        validate_policy_config(
            {"stages": {"dlp": {"does_not_exist": {"enabled": True}}}},
            version=1,
            name="invalid",
        )

    assert error.value.status_code == 422
    assert "dlp.does_not_exist" in str(error.value.detail)


def test_guard_schemas_expose_config_models() -> None:
    schemas = {item.name: item for item in guard_schemas()}

    assert "dlp.pii" in schemas
    assert schemas["dlp.pii"].stage == "dlp"
    assert "threshold" in schemas["dlp.pii"].schema_["properties"]


def test_diff_reports_nested_add_change_and_remove() -> None:
    before = {
        "fail_fast": True,
        "stages": {"dlp": {"pii": {"threshold": 0.5}, "secrets": {"enabled": True}}},
    }
    after = {
        "fail_fast": False,
        "stages": {"dlp": {"pii": {"threshold": 0.7}, "keyword": {"enabled": True}}},
    }

    changes = {item.path: (item.before, item.after) for item in diff_configs(before, after)}

    assert changes["fail_fast"] == (True, False)
    assert changes["stages.dlp.pii.threshold"] == (0.5, 0.7)
    assert changes["stages.dlp.keyword"] == (None, {"enabled": True})
    assert changes["stages.dlp.secrets"] == ({"enabled": True}, None)
