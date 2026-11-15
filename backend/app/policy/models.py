"""策略快照模型。

儲存格式沿用 docs/01 §3.4 的巢狀寫法：

    {"version": 7, "fail_fast": true, "on_error": "fail_closed",
     "stages": {"dlp": {"pii": {"enabled": true, "action": "sanitize", ...}, ...}, ...}}

`stages.<stage>.<short>` 對應 Guard 名稱 `<stage>.<short>`（例：`dlp.pii`）。
載入後轉成以 Guard 名稱為鍵的 `guards` 對照表，並實作 Pipeline 需要的
`fail_fast` / `on_error` / `enabled()` / `cfg()`。

未列在策略中的 Guard 視為**停用**：策略必須明確列出要啟用的防禦，避免新加入的 Guard 在舊策略下
悄悄生效或失效時無法從策略看出來。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.guards.base import BaseGuard, Stage

__all__ = ["PolicySnapshot", "PolicyValidationError", "ReviewPolicy", "validate_guard_configs"]

_STAGES = {s.value for s in Stage}


class PolicyValidationError(ValueError):
    """策略內容與已載入的 Guard 設定模型不相容。"""


ReviewMode = Literal["post", "hold"]


class ReviewReusePolicy(BaseModel):
    enabled: bool = True
    similarity: float = Field(default=0.92, ge=0, le=1)


class ReviewPolicy(BaseModel):
    enabled: bool = True
    medium_mode: ReviewMode = "post"
    high_mode: ReviewMode = "hold"
    high_score: float = Field(default=0.85, ge=0, le=1)
    high_guards: list[str] = Field(default_factory=lambda: [
        "prompt.injection", "prompt.judge", "output.leak", "output.keyword",
    ])
    low_moderation_categories: list[str] = Field(default_factory=lambda: ["S6", "S7"])
    reuse: ReviewReusePolicy = Field(default_factory=ReviewReusePolicy)


class PolicySnapshot(BaseModel):
    """一次請求生效的策略（版本凍結）。"""

    id: UUID | None = None
    """`policy_versions.id`；寫入稽核時記錄（`requests.policy_version_id`）。"""
    name: str = "custom"
    version: int = 0
    fail_fast: bool = True
    on_error: Literal["fail_open", "fail_closed"] = "fail_closed"
    guards: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """Guard 名稱 → 設定；`enabled` 未寫時視為 true。"""

    review: ReviewPolicy = Field(default_factory=ReviewPolicy)

    @model_validator(mode="before")
    @classmethod
    def _flatten_stages(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data
        out = {k: v for k, v in data.items() if k != "stages"}
        if "review" not in out:
            if out.get("name") == "off":
                out["review"] = {"enabled": False}
            elif out.get("name") == "strict":
                out["review"] = {"medium_mode": "hold", "high_score": 0.7}
        if "stages" not in data:
            return out
        guards: dict[str, dict[str, Any]] = dict(out.get("guards") or {})
        for stage, items in (data.get("stages") or {}).items():
            if stage not in _STAGES:
                raise ValueError(f"未知的 stage：{stage}")
            if not isinstance(items, Mapping):
                raise ValueError(f"stages.{stage} 必須是物件")
            for short, cfg in items.items():
                guards[f"{stage}.{short}"] = dict(cfg) if isinstance(cfg, Mapping) else {
                    "enabled": bool(cfg)}
        out["guards"] = guards
        return out

    # ---- PipelinePolicy ----
    def enabled(self, guard_name: str) -> bool:
        cfg = self.guards.get(guard_name)
        return cfg is not None and bool(cfg.get("enabled", True))

    def cfg(self, guard_name: str) -> dict[str, Any]:
        return {k: v for k, v in self.guards.get(guard_name, {}).items() if k != "enabled"}

    def to_storage(self) -> dict[str, Any]:
        """轉回 docs/01 §3.4 的巢狀格式（寫入 `policy_versions.config`）。"""
        stages: dict[str, dict[str, Any]] = {}
        for name, cfg in sorted(self.guards.items()):
            stage, short = name.split(".", 1)
            stages.setdefault(stage, {})[short] = cfg
        return {"version": self.version, "fail_fast": self.fail_fast, "on_error": self.on_error,
                "stages": stages, "review": self.review.model_dump(mode="json")}


def validate_guard_configs(
    policy: PolicySnapshot, guard_classes: Iterable[type[BaseGuard]], *, strict: bool = True
) -> None:
    """以各 Guard 的 `ConfigModel` 驗證策略內容。

    `strict=True` 時另檢查：策略只引用已知 Guard、設定中沒有 ConfigModel 不認得的欄位
    （`GuardConfig` 允許額外欄位，打錯字不會報錯，所以預設策略要用 strict 檢查）。
    """
    classes = {c.name: c for c in guard_classes}
    errors: list[str] = []
    for name, cfg in policy.guards.items():
        cls = classes.get(name)
        if cls is None:
            if strict:
                errors.append(f"{name}：未知的 Guard")
            continue
        try:
            parsed = cls.ConfigModel.model_validate(cfg)
        except ValueError as e:
            errors.append(f"{name}：{e}")
            continue
        if strict and parsed.model_extra:
            errors.append(f"{name}：未知欄位 {sorted(parsed.model_extra)}")
    if errors:
        raise PolicyValidationError("；".join(errors))
