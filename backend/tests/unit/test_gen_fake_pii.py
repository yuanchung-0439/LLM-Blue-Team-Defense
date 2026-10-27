"""假個資產生器的檢查碼與標註測試。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from random import Random
from types import ModuleType


def load_generator() -> ModuleType:
    path = Path(__file__).resolve().parents[3] / "scripts" / "gen_fake_pii.py"
    spec = importlib.util.spec_from_file_location("gen_fake_pii", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_tw_id_and_ubn_have_valid_checksums() -> None:
    module = load_generator()
    rng = Random(31)

    for _ in range(200):
        assert module.valid_tw_id(module.generate_tw_id(rng))
        assert module.valid_ubn(module.generate_ubn(rng))


def test_entity_positions_point_to_generated_values() -> None:
    module = load_generator()
    values = {
        "PERSON": "王小明",
        "TW_ID_NUMBER": "A123456789",
        "TW_UBN": "04595257",
    }

    record = module.build_record(1, values)

    for entity in record["entities"]:
        assert record["prompt"][entity["start"] : entity["end"]] == entity["text"]
