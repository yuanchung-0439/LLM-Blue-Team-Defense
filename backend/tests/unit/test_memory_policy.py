"""記憶防護出現在策略預設值和設定驗證中。"""

from app.guards.registry import discover_guard_classes
from app.policy.defaults import get_default
from app.policy.models import validate_guard_configs


def test_default_memory_policy() -> None:
    classes = discover_guard_classes()
    for name, threshold in (("balanced", 0.75), ("strict", 0.8)):
        policy = get_default(name)
        assert policy.enabled("memory.write")
        assert policy.enabled("memory.recall")
        assert policy.cfg("memory.recall")["min_similarity"] == threshold
        validate_guard_configs(policy, classes)
    assert not get_default("off").enabled("memory.write")
    assert not get_default("off").enabled("memory.recall")
