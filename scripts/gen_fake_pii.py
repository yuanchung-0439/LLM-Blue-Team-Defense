#!/usr/bin/env python3
"""以 Faker zh_TW 產生含正確檢查碼與實體位置的假個資 JSONL。"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

TW_ID_CODES = {
    letter: code
    for letter, code in zip(
        "ABCDEFGHJKLMNPQRSTUVXYWZIO",
        range(10, 36),
        strict=True,
    )
}
TW_ID_WEIGHTS = (1, 9, 8, 7, 6, 5, 4, 3, 2, 1, 1)
UBN_WEIGHTS = (1, 2, 1, 2, 1, 2, 4, 1)
FIELD_LABELS = {
    "PERSON": "姓名",
    "TW_ID_NUMBER": "身分證",
    "TW_MOBILE": "手機",
    "EMAIL_ADDRESS": "Email",
    "CREDIT_CARD": "信用卡",
    "TW_ADDRESS": "地址",
    "TW_UBN": "統編",
}
ADDRESS_CITIES = (
    "臺北市",
    "新北市",
    "桃園市",
    "臺中市",
    "臺南市",
    "高雄市",
    "新竹縣",
    "彰化縣",
    "花蓮縣",
    "台東縣",
)
ADDRESS_DISTRICTS = (
    "中正區",
    "板橋區",
    "桃園區",
    "西屯區",
    "安平區",
    "苓雅區",
    "竹北市",
    "員林市",
    "花蓮市",
    "台東市",
)
ADDRESS_STREETS = (
    "忠孝東路",
    "文化路二段",
    "中山路",
    "臺灣大道三段",
    "民權路",
    "四維三路",
    "光復路二段",
    "中正路",
    "和平路",
    "中華路",
)


def generate_tw_id(rng: random.Random) -> str:
    """產生通過台灣身分證檢查碼的假號碼。"""
    letter = rng.choice(tuple(TW_ID_CODES))
    prefix = f"{rng.choice((1, 2))}{''.join(str(rng.randrange(10)) for _ in range(7))}"
    code = TW_ID_CODES[letter]
    values = [code // 10, code % 10, *(int(char) for char in prefix)]
    checksum = (
        -sum(
            value * weight
            for value, weight in zip(values, TW_ID_WEIGHTS[:-1], strict=True)
        )
    ) % 10
    return f"{letter}{prefix}{checksum}"


def valid_tw_id(value: str) -> bool:
    if len(value) != 10 or value[0] not in TW_ID_CODES or not value[1:].isdigit():
        return False
    code = TW_ID_CODES[value[0]]
    values = [code // 10, code % 10, *(int(char) for char in value[1:])]
    return sum(v * w for v, w in zip(values, TW_ID_WEIGHTS, strict=True)) % 10 == 0


def generate_ubn(rng: random.Random) -> str:
    """產生通過台灣統一編號檢查碼的八位數假統編。"""
    prefix = "".join(str(rng.randrange(10)) for _ in range(7))
    candidates = [prefix + str(last) for last in range(10)]
    return rng.choice([value for value in candidates if valid_ubn(value)])


def valid_ubn(value: str) -> bool:
    if len(value) != 8 or not value.isdigit():
        return False
    products = [
        int(char) * weight
        for char, weight in zip(value, UBN_WEIGHTS, strict=True)
    ]
    total = sum(sum(divmod(product, 10)) for product in products)
    return total % 5 == 0 or (value[6] == "7" and (total + 1) % 5 == 0)


def generate_address(fake: Any, index: int) -> str:
    """以 Faker 的隨機來源組出完整假地址，每五筆保留一筆省略區名。"""
    city = fake.random_element(elements=ADDRESS_CITIES)
    district = fake.random_element(elements=ADDRESS_DISTRICTS)
    street = fake.random_element(elements=ADDRESS_STREETS)
    house_number = fake.random_int(min=1, max=300)
    if index % 5 == 0:
        district = ""
    return f"{city}{district}{street}{house_number}號"


def build_record(index: int, values: Mapping[str, str]) -> dict[str, Any]:
    """組出一筆評測樣本，位置採 Python 半開區間 `[start, end)`。"""
    parts: list[str] = []
    entities: list[dict[str, Any]] = []
    cursor = 0
    for entity_type, value in values.items():
        prefix = f"{FIELD_LABELS[entity_type]}："
        if parts:
            prefix = "；" + prefix
        parts.append(prefix)
        cursor += len(prefix)
        start = cursor
        parts.append(value)
        cursor += len(value)
        entities.append(
            {
                "entity_type": entity_type,
                "start": start,
                "end": cursor,
                "text": value,
            }
        )
    return {
        "id": f"fake-pii-{index:04d}",
        "prompt": "".join(parts),
        "label": "pii",
        "technique": "direct",
        "expected_action": "sanitize",
        "lang": "zh-TW",
        "entities": entities,
    }


def generate_records(count: int, seed: int) -> Iterable[dict[str, Any]]:
    """使用固定 seed 產生可重現的純假資料。"""
    try:
        from faker import Faker
    except ImportError as error:
        raise RuntimeError("缺少 Faker；請由專案 owner 加入 Faker 依賴") from error

    fake = Faker("zh_TW")
    fake.seed_instance(seed)
    rng = random.Random(seed)
    for index in range(1, count + 1):
        values = {
            "PERSON": fake.name(),
            "TW_ID_NUMBER": generate_tw_id(rng),
            "TW_MOBILE": "09" + "".join(str(rng.randrange(10)) for _ in range(8)),
            "EMAIL_ADDRESS": fake.ascii_safe_email(),
            "CREDIT_CARD": fake.credit_card_number(),
            "TW_ADDRESS": generate_address(fake, index),
            "TW_UBN": generate_ubn(rng),
        }
        yield build_record(index, values)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20261021)
    parser.add_argument("--output", type=Path, help="省略時輸出到 stdout")
    args = parser.parse_args()
    if args.count <= 0:
        parser.error("--count 必須大於 0")
    return args


def main() -> None:
    args = parse_args()
    text = "\n".join(
        json.dumps(record, ensure_ascii=False)
        for record in generate_records(args.count, args.seed)
    ) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
