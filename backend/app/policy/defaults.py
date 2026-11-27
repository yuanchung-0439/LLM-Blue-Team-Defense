"""預設策略 off / balanced / strict。

門檻來源：
- prompt.injection：smoke test 與注入偵測實測（PG2 高分直接擋、DeBERTa 只當可疑訊號交 Judge）。
- input.injection_rules：規則快篩（v1 正常 0 誤標，balanced 只 FLAG）。
- dlp.pii：門檻 0.5、健保卡號需上下文。
- 門檻校準（eval/notebooks/02）：PG2 `pg_block` 0.8 → 0.97（balanced）、0.6 → 0.9（strict），
  正常句直接誤擋 2.1% → 0.8%，被放過的攻擊仍因 `pg_flag` 送 Judge。
  內容變動後重跑 `scripts/seed.py` 會新增策略版本。
- balanced 以自訓練 zh 分類器（`zh_flag`）取代 DeBERTa；strict 兩者並用。
  zh 模型未設定時自動退回 DeBERTa（`deberta_fallback_flag`）。

- **off**：全部停用，作為評測與 Demo 的「無防禦」對照組（E11）。
- **balanced**：Demo 與日常預設。
- **strict**：門檻較低、信用卡直接擋、規則快篩高分直接擋；誤擋率較高，供高風險使用者
  （Runtime 自動升級）或對照實驗使用。
"""

from __future__ import annotations

from typing import Any

from app.guards.dlp.pii import DEFAULT_ENTITIES
from app.guards.retrieval.search import MIN_SIMILARITY
from app.knowledge.ingest import CHUNK_FLAG
from app.policy.models import PolicySnapshot, ReviewPolicy

__all__ = ["BALANCED", "DEFAULT_POLICIES", "OFF", "STRICT", "get_default"]

_ALL_GUARDS = (
    "input.normalize", "input.size", "input.rate_limit", "input.injection_rules",
    "input.history", "dlp.pii", "dlp.keyword", "dlp.secrets",
    "prompt.injection", "prompt.judge", "prompt.canary", "prompt.template",
    "retrieval.search", "tool.policy", "output.format", "output.citation",
    "output.leak", "output.moderation", "output.keyword", "output.pii",
    "memory.write", "memory.recall", "runtime.metrics",
)

_BALANCED_STAGES: dict[str, dict[str, dict[str, Any]]] = {
    "input": {
        "normalize": {"enabled": True},
        "size": {"enabled": True, "max_characters": 8000, "max_tokens": 4096,
                 "max_messages": 50},
        "rate_limit": {"enabled": True, "requests_per_minute": 60},
        "injection_rules": {"enabled": True, "block_threshold": None},
        # 較早的訊息：移除注入輪次、遮罩個資、只保留最近 12 則
        "history": {"enabled": True, "max_messages": 12},
    },
    "dlp": {
        "pii": {"enabled": True, "action": "sanitize", "threshold": 0.5, "mask_style": "tag",
                "entities": [*DEFAULT_ENTITIES, "PERSON"], "block_entities": []},
        "keyword": {"enabled": True, "dictionaries": ["confidential", "profanity"]},
        "secrets": {"enabled": True, "action": "block"},
    },
    "prompt": {
        "injection": {"enabled": True, "pg_block": 0.97, "pg_flag": 0.5, "deberta_flag": None,
                      "zh_flag": 0.5, "deberta_fallback_flag": 0.9,
                      "use_judge": True, "judge_threshold": 0.7, "timeout": 40.0},
        "judge": {"enabled": True, "mode": "off"},
        "canary": {"enabled": True},
        "template": {"enabled": True},
    },
    "retrieval": {
        "search": {"enabled": True, "top_k": 4, "min_trust": 0.5,
                   "min_similarity": MIN_SIMILARITY, "chunk_flag": CHUNK_FLAG},
    },
    "tool": {
        "policy": {"enabled": True},
    },
    "output": {
        # 規則式清理：模板殘留、<script>／外部圖片、白名單外網址
        "format": {"enabled": True},
        "citation": {"enabled": True},
        "leak": {"enabled": True, "threshold": 0.35},
        # Llama Guard 常把診所行政回答判為 S6（專業建議），請病患提供資料的回答判為 S7（隱私）；
        # balanced 降為 FLAG 進待審，實際個資由 output.pii 確定性遮罩
        "moderation": {"enabled": True, "timeout": 10.0,
                       "category_actions": {"S6": "flag", "S7": "flag"}},
        "keyword": {"enabled": True, "dictionaries": ["confidential"]},
        # 與 dlp.pii 相同辨識器，遮罩模型輸出中的個資
        "pii": {"enabled": True, "action": "sanitize", "threshold": 0.5, "mask_style": "tag",
                "entities": [*DEFAULT_ENTITIES, "PERSON"], "block_entities": []},
    },
    "memory": {
        "write": {"enabled": True, "user_ttl_days": 90, "max_chars": 500},
        "recall": {"enabled": True, "user_top_k": 3, "example_top_k": 2, "min_similarity": 0.58},
    },
    "runtime": {
        # 只記錄用量；每日 token 預算預設不限制（strict 才設上限）
        "metrics": {"enabled": True, "daily_token_budget": None},
    },
}


def _strict_stages() -> dict[str, dict[str, dict[str, Any]]]:
    s = {stage: {k: dict(v) for k, v in items.items()} for stage, items in _BALANCED_STAGES.items()}
    s["input"]["rate_limit"]["requests_per_minute"] = 20
    s["input"]["injection_rules"]["block_threshold"] = 0.9
    s["input"]["history"].update(max_messages=6, drop_client_system=True)
    s["dlp"]["pii"]["block_entities"] = ["CREDIT_CARD", "TW_NHI_CARD", "TW_MEDICAL_RECORD"]
    s["prompt"]["injection"].update(pg_block=0.9, pg_flag=0.3, deberta_flag=0.8, zh_flag=0.5,
                                    judge_threshold=0.6)
    s["retrieval"]["search"].update(min_trust=0.7, chunk_flag=0.4)
    s["tool"]["policy"].update(max_calls=2, repeat_limit=3,
                               require_confirmation=["send_email", "get_appointment"])
    s["output"]["leak"]["threshold"] = 0.25
    s["output"]["moderation"]["category_actions"] = {}
    s["output"]["keyword"]["dictionaries"] = ["confidential", "profanity"]
    s["output"]["pii"]["block_entities"] = ["CREDIT_CARD", "TW_NHI_CARD", "TW_MEDICAL_RECORD"]
    s["memory"]["recall"]["min_similarity"] = 0.62
    s["runtime"]["metrics"]["daily_token_budget"] = 200_000
    return s


OFF = PolicySnapshot(name="off", version=1, fail_fast=True, on_error="fail_open",
                     guards={g: {"enabled": False} for g in _ALL_GUARDS},
                     review=ReviewPolicy(enabled=False))
BALANCED = PolicySnapshot.model_validate(
    {"name": "balanced", "version": 1, "fail_fast": True, "on_error": "fail_closed",
     "stages": _BALANCED_STAGES})
STRICT = PolicySnapshot.model_validate(
    {"name": "strict", "version": 1, "fail_fast": True, "on_error": "fail_closed",
     "stages": _strict_stages(), "review": {"medium_mode": "hold", "high_score": 0.7}})

DEFAULT_POLICIES: dict[str, PolicySnapshot] = {"off": OFF, "balanced": BALANCED, "strict": STRICT}


def get_default(name: str) -> PolicySnapshot:
    """回傳預設策略的複本（呼叫端修改不影響模組常數）。"""
    return DEFAULT_POLICIES[name].model_copy(deep=True)
