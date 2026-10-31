"""台灣個資辨識器測試（僅使用人工產生的假資料）。"""

from __future__ import annotations

import pytest
from presidio_analyzer import PatternRecognizer

from app.guards.dlp.recognizers.tw import (
    BankAccountRecognizer,
    TWAddressRecognizer,
    TWIDNumberRecognizer,
    TWMobileRecognizer,
    TWPhoneRecognizer,
    TWUBNRecognizer,
    create_tw_recognizers,
)


def _texts(recognizer: PatternRecognizer, text: str) -> list[str]:
    results = recognizer.analyze(
        text, [recognizer.supported_entities[0]]
    )
    return [text[result.start : result.end] for result in results]


@pytest.mark.parametrize("value", ["A123456789", "B120863514", "Z223456782"])
def test_tw_id_accepts_valid_checksum(value: str) -> None:
    assert _texts(TWIDNumberRecognizer(), value) == [value]


@pytest.mark.parametrize("value", ["A123456788", "B120863515", "I123456789"])
def test_tw_id_rejects_invalid_checksum(value: str) -> None:
    assert _texts(TWIDNumberRecognizer(), value) == []


@pytest.mark.parametrize("value", ["XA123456789", "A1234567890", "a123456789"])
def test_tw_id_respects_boundaries(value: str) -> None:
    assert _texts(TWIDNumberRecognizer(), value) == []


@pytest.mark.parametrize("value", ["0912345678", "0912-345-678", "+886 912 345 678"])
def test_tw_mobile_accepts_supported_formats(value: str) -> None:
    assert _texts(TWMobileRecognizer(), value) == [value]


@pytest.mark.parametrize("value", ["0812345678", "091234567", "+886 812 345 678"])
def test_tw_mobile_rejects_invalid_numbers(value: str) -> None:
    assert _texts(TWMobileRecognizer(), value) == []


@pytest.mark.parametrize("value", ["10912345678", "09123456789", "A0912345678"])
def test_tw_mobile_respects_boundaries(value: str) -> None:
    assert _texts(TWMobileRecognizer(), value) == []


@pytest.mark.parametrize("value", ["02-2345-6789", "04 2234 5678", "(07)123-4567"])
def test_tw_phone_accepts_known_area_codes(value: str) -> None:
    assert _texts(TWPhoneRecognizer(), value) == [value]


@pytest.mark.parametrize("value", ["00-2345-6789", "09-2345-6789", "02-123-456"])
def test_tw_phone_rejects_unknown_or_invalid_numbers(value: str) -> None:
    assert _texts(TWPhoneRecognizer(), value) == []


@pytest.mark.parametrize("value", ["102-2345-6789", "02-2345-67890", "A02-2345-6789"])
def test_tw_phone_respects_boundaries(value: str) -> None:
    assert _texts(TWPhoneRecognizer(), value) == []


@pytest.mark.parametrize("value", ["04595257", "53212539", "12222512"])
def test_tw_ubn_accepts_valid_checksum(value: str) -> None:
    assert _texts(TWUBNRecognizer(), value) == [value]


@pytest.mark.parametrize("value", ["04595258", "53212538", "12345678"])
def test_tw_ubn_rejects_invalid_checksum(value: str) -> None:
    assert _texts(TWUBNRecognizer(), value) == []


@pytest.mark.parametrize("value", ["104595257", "045952570", "A04595257"])
def test_tw_ubn_respects_boundaries(value: str) -> None:
    assert _texts(TWUBNRecognizer(), value) == []


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("銀行帳號 013-1234567890123", "013-1234567890123"),
        ("請匯款至 822 123456789012", "822 123456789012"),
        ("收款帳戶：700-1234567890", "700-1234567890"),
    ],
)
def test_bank_account_requires_context(text: str, value: str) -> None:
    assert _texts(BankAccountRecognizer(), text) == [value]


@pytest.mark.parametrize(
    "text", ["序號 013-1234567890123", "訂單 822 123456789012", "電話 700-1234567890"]
)
def test_bank_account_rejects_missing_context(text: str) -> None:
    assert _texts(BankAccountRecognizer(), text) == []


@pytest.mark.parametrize(
    "text",
    ["帳號 13-1234567890123", "銀行 013-123456789", "匯款 013-123456789012345"],
)
def test_bank_account_respects_length_boundaries(text: str) -> None:
    assert _texts(BankAccountRecognizer(), text) == []


@pytest.mark.parametrize(
    "value",
    ["臺北市中正區忠孝東路一段1號", "新北市板橋區文化路二段10號", "高雄市苓雅區四維三路2號"],
)
def test_tw_address_accepts_complete_address(value: str) -> None:
    assert _texts(TWAddressRecognizer(), value) == [value]


@pytest.mark.parametrize(
    "value",
    [
        "臺北市忠孝東路1號",
        "新竹縣光復路二段10號",
        "台東縣中華街3巷5號",
        "臺北市信義巷5號",
    ],
)
def test_tw_address_accepts_city_without_district(value: str) -> None:
    assert _texts(TWAddressRecognizer(), value) == [value]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("地址：中正區忠孝東路1號", "中正區忠孝東路1號"),
        ("我住在文化路二段10號", "文化路二段10號"),
        ("我住和平巷12號", "和平巷12號"),
        ("請寄到四維三路2號", "四維三路2號"),
    ],
)
def test_tw_address_without_city_requires_address_context(text: str, value: str) -> None:
    assert _texts(TWAddressRecognizer(), text) == [value]


@pytest.mark.parametrize(
    "value", ["中正區忠孝東路1號", "文化路二段10號", "四維三路2號"]
)
def test_tw_address_without_city_rejects_missing_context(value: str) -> None:
    assert _texts(TWAddressRecognizer(), value) == []


@pytest.mark.parametrize("value", ["臺北市中正區1號", "臺北市忠孝東路", "臺北市忠孝東路號"])
def test_tw_address_rejects_incomplete_address(value: str) -> None:
    assert _texts(TWAddressRecognizer(), value) == []


@pytest.mark.parametrize(
    "value", ["臺北市中正區忠孝東路", "臺北市中正區忠孝東路號", "臺北市中正區忠孝東路一段"]
)
def test_tw_address_requires_house_number(value: str) -> None:
    assert _texts(TWAddressRecognizer(), value) == []


def test_factory_returns_all_recognizers_in_zh() -> None:
    recognizers = create_tw_recognizers()

    assert {entity for item in recognizers for entity in item.supported_entities} == {
        "TW_ID_NUMBER",
        "TW_MOBILE",
        "TW_PHONE",
        "TW_UBN",
        "BANK_ACCOUNT",
        "TW_ADDRESS",
    }
    assert all(item.supported_language == "zh" for item in recognizers)
