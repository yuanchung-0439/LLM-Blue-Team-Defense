"""人工審查共用型別。"""

from typing import Literal

RiskLevel = Literal["low", "medium", "high"]
SuggestedAction = Literal["approve", "reject"]
