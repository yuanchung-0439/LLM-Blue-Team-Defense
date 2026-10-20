"""Guard 核心介面（已凍結）。

每一項防禦技術都實作 `BaseGuard`，Pipeline 只負責依序執行與彙整決策，
新增技術不需改動 Pipeline。規格見 docs/01 §3.1–3.3。

⚠ 本檔合併後屬於凍結介面：任何修改都需要 A、B、C 三人同意。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from app.pipeline.context import GuardContext

__all__ = ["Action", "BaseGuard", "GuardConfig", "GuardResult", "Stage"]


class Stage(StrEnum):
    """防禦層。值即為策略 JSON `stages` 的 key 與 Guard 名稱前綴（例：`dlp.pii`）。"""

    INPUT = "input"
    DLP = "dlp"
    PROMPT = "prompt"
    RETRIEVAL = "retrieval"
    TOOL = "tool"
    OUTPUT = "output"
    MEMORY = "memory"
    RUNTIME = "runtime"


class Action(StrEnum):
    """Guard 的處置動作。嚴重度：ALLOW < SANITIZE < FLAG < BLOCK（docs/01 §3.2）。

    因為是 `StrEnum`，`<`、`max()` 會比較字串而不是嚴重度；
    比較嚴重度一律用 `severity` 或 `Action.worst()`。
    """

    ALLOW = "allow"  # 放行
    SANITIZE = "sanitize"  # 修改內容後放行（遮罩、移除隱形字元）
    FLAG = "flag"  # 放行但記錄為可疑，進待審佇列
    BLOCK = "block"  # 阻擋，回傳安全拒答

    @property
    def severity(self) -> int:
        """嚴重度數值：ALLOW=0、SANITIZE=1、FLAG=2、BLOCK=3。"""
        return _SEVERITY[self]

    @classmethod
    def worst(cls, *actions: Action) -> Action:
        """回傳最嚴重的動作；沒有任何動作時回傳 ALLOW。"""
        return max(actions, key=_SEVERITY.__getitem__, default=cls.ALLOW)


_SEVERITY: dict[Action, int] = {
    Action.ALLOW: 0,
    Action.SANITIZE: 1,
    Action.FLAG: 2,
    Action.BLOCK: 3,
}


class GuardResult(BaseModel):
    """單一 Guard 對一次請求的判斷結果，會寫入 `guard_results` 表並經 SSE 推給前端。"""

    guard: str
    """Guard 名稱，格式 `<stage>.<name>`，例：`dlp.pii`。"""
    stage: Stage
    action: Action
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    """0–1 風險分數；規則型 Guard 可留空。"""
    reasons: list[str] = Field(default_factory=list)
    """可解釋原因，例：`["TW_ID_NUMBER@12-22"]`、`["guard_error:TimeoutError"]`。"""
    findings: list[dict[str, Any]] = Field(default_factory=list)
    """結構化發現（實體類型、位置、命中詞）。不得放原始個資，只放位置、類型與雜湊。"""
    modified_text: str | None = None
    """SANITIZE 時的改寫結果；Pipeline 會把它交給下一層（docs/01 §3.2 第 3 點）。"""
    latency_ms: float = 0.0
    """由 Pipeline 量測並填入，Guard 本身不用設定。"""
    seq: int | None = None
    """本次請求內的執行序號（0 起算），由 Pipeline 在加入 `ctx.results` 時填入。"""


class GuardConfig(BaseModel):
    """所有 Guard 設定的共同欄位；各 Guard 以子類別擴充並指定為 `ConfigModel`。

    策略 JSON 中未列出的欄位會被保留（`extra="allow"`），方便策略先行、程式後補。
    """

    model_config = ConfigDict(extra="allow")

    enabled: bool = True
    action: Action | None = None
    """命中時採取的動作；None 表示由 Guard 自行決定。"""
    timeout: float = Field(default=2.0, gt=0)
    """單一 Guard 逾時秒數（docs/01 §3.2 第 6 點）。"""


class BaseGuard(ABC):
    """所有防禦技術的共同介面。

    子類別必須設定 `name`、`stage` 並實作 `check()`::

        class PIIGuard(BaseGuard):
            name = "dlp.pii"
            stage = Stage.DLP
            ConfigModel = PIIConfig

            async def load(self) -> None:
                self.analyzer = ...          # 預載模型（ADR-6）

            async def check(self, ctx, cfg):
                ...
                return self.result(Action.SANITIZE, modified_text=masked)
    """

    name: ClassVar[str]
    """唯一名稱，格式 `<stage>.<name>`；同時是策略 JSON 與 `guard_results.guard` 的 key。"""
    stage: ClassVar[Stage]
    ConfigModel: ClassVar[type[GuardConfig]] = GuardConfig
    """設定的 Pydantic 模型；`GET /api/v1/guards` 以 `model_json_schema()` 產生表單。"""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if getattr(cls, "__abstractmethods__", None):
            return  # 仍為抽象的中介類別，不檢查
        for attr in ("name", "stage"):
            if not hasattr(cls, attr):
                raise TypeError(f"{cls.__name__} 必須設定類別屬性 `{attr}`")
        if not isinstance(cls.stage, Stage):
            raise TypeError(f"{cls.__name__}.stage 必須是 Stage")
        prefix = f"{cls.stage.value}."
        if not cls.name.startswith(prefix):
            raise TypeError(f"{cls.__name__}.name 必須以 `{prefix}` 開頭，目前為 `{cls.name}`")

    async def load(self) -> None:  # noqa: B027 - 預設為 no-op，可選擇覆寫
        """啟動時（FastAPI lifespan）預載模型或詞庫；預設不做事。"""

    @abstractmethod
    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        """檢查一次請求並回傳結果。

        - 讀取文字一律用 `ctx.current_text`（已套用前面各層的 SANITIZE）。
        - 不要自行修改 `ctx.results` 或 `ctx.current_text`，由 Pipeline 統一處理。
        - 可直接丟出例外；Pipeline 會依策略 `on_error` 轉成 ALLOW 或 BLOCK 並記錄。
        - `cfg` 是此 Guard 在策略 JSON 中的設定；需要型別時用 `self.parse_config(cfg)`。
        """

    def parse_config(self, cfg: dict[str, Any]) -> GuardConfig:
        """以 `ConfigModel` 驗證並轉換設定。"""
        return self.ConfigModel.model_validate(cfg)

    def result(self, action: Action, **fields: Any) -> GuardResult:
        """建立帶有本 Guard `name`、`stage` 的 `GuardResult`。"""
        return GuardResult(guard=self.name, stage=self.stage, action=action, **fields)
