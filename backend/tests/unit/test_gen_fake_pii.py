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


class _FakeAddressProvider:
    def __init__(self) -> None:
        self._values = iter(("臺北市", "中正區", "忠孝東路"))

    def random_element(self, elements: tuple[str, ...]) -> str:
        del elements
        return next(self._values)

    def random_int(self, min: int, max: int) -> int:
        assert (min, max) == (1, 300)
        return 25


def test_generated_addresses_are_complete_with_periodic_district_omission() -> None:
    module = load_generator()

    complete = module.generate_address(_FakeAddressProvider(), 1)
    omitted = module.generate_address(_FakeAddressProvider(), 5)

    assert complete == "臺北市中正區忠孝東路25號"
    assert omitted == "臺北市忠孝東路25號"
