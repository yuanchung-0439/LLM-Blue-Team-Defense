"""台灣格式的 Presidio 自訂辨識器。

只負責找出位置與驗證格式；呼叫端不得把命中的原文寫入 finding 或日誌。
"""

from __future__ import annotations

import re
from typing import Any

from presidio_analyzer import Pattern, PatternRecognizer, RecognizerResult

__all__ = [
    "BankAccountRecognizer",
    "TWAddressRecognizer",
    "TWIDNumberRecognizer",
    "TWMobileRecognizer",
    "TWPhoneRecognizer",
    "TWUBNRecognizer",
    "create_tw_recognizers",
]

_TW_ID_CODES = {
    letter: code
    for letter, code in zip(
        "ABCDEFGHJKLMNPQRSTUVXYWZIO",
        (10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25,
         26, 27, 28, 29, 30, 31, 32, 33, 34, 35),
        strict=True,
    )
}


class TWIDNumberRecognizer(PatternRecognizer):
    """辨識並驗證台灣身分證與新式居留證號。"""

    def __init__(self) -> None:
        super().__init__(
            supported_entity="TW_ID_NUMBER",
            supported_language="zh",
            context=["身分證", "身份證", "證號", "ID"],
            patterns=[
                Pattern(
                    "台灣身分證／居留證",
                    r"(?<![A-Za-z0-9])[A-Z][1289]\d{8}(?![A-Za-z0-9])",
                    0.85,
                )
            ],
        )

    def validate_result(self, pattern_text: str) -> bool:
        if not re.fullmatch(r"[A-Z][1289]\d{8}", pattern_text):
            return False
        code = _TW_ID_CODES.get(pattern_text[0])
        if code is None:
            return False
        values = [code // 10, code % 10, *(int(char) for char in pattern_text[1:])]
        weights = (1, 9, 8, 7, 6, 5, 4, 3, 2, 1, 1)
        return sum(value * weight for value, weight in zip(values, weights, strict=True)) % 10 == 0


class TWMobileRecognizer(PatternRecognizer):
    """辨識台灣手機號碼。"""

    def __init__(self) -> None:
        super().__init__(
            supported_entity="TW_MOBILE",
            supported_language="zh",
            context=["手機", "電話", "聯絡"],
            patterns=[
                Pattern(
                    "台灣手機",
                    r"(?<![A-Za-z0-9])(?:\+?886[-\s]?|0)9\d{2}[-\s]?\d{3}[-\s]?\d{3}"
                    r"(?![A-Za-z0-9])",
                    0.8,
                )
            ],
        )


class TWPhoneRecognizer(PatternRecognizer):
    """辨識具有有效區碼的台灣市內電話。"""

    def __init__(self) -> None:
        areas = r"(?:0826|0836|037|049|082|089|02|03|04|05|06|07|08)"
        super().__init__(
            supported_entity="TW_PHONE",
            supported_language="zh",
            context=["電話", "TEL", "市話"],
            patterns=[
                Pattern(
                    "台灣市話",
                    rf"(?<![A-Za-z0-9])(?:\({areas}\)|{areas})[-\s]?\d{{3,4}}[-\s]?\d{{4}}"
                    r"(?![A-Za-z0-9])",
                    0.75,
                )
            ],
        )


class TWUBNRecognizer(PatternRecognizer):
    """辨識並驗證台灣統一編號。"""

    def __init__(self) -> None:
        super().__init__(
            supported_entity="TW_UBN",
            supported_language="zh",
            context=["統編", "統一編號", "公司編號"],
            patterns=[
                Pattern(
                    "台灣統一編號",
                    r"(?<![A-Za-z0-9])\d{8}(?![A-Za-z0-9])",
                    0.65,
                )
            ],
        )

    def validate_result(self, pattern_text: str) -> bool:
        if not re.fullmatch(r"\d{8}", pattern_text):
            return False
        products = [
            int(char) * weight
            for char, weight in zip(
                pattern_text, (1, 2, 1, 2, 1, 2, 4, 1), strict=True
            )
        ]
        total = sum(divmod(product, 10)[0] + divmod(product, 10)[1] for product in products)
        return total % 5 == 0 or (pattern_text[6] == "7" and (total + 1) % 5 == 0)


class BankAccountRecognizer(PatternRecognizer):
    """只在附近有銀行語境時辨識三碼銀行代碼加帳號。"""

    _CONTEXT = re.compile(r"銀行|帳號|帳戶|匯款|收款")

    def __init__(self) -> None:
        super().__init__(
            supported_entity="BANK_ACCOUNT",
            supported_language="zh",
            context=["銀行", "帳號", "帳戶", "匯款", "收款"],
            patterns=[
                Pattern(
                    "台灣銀行帳號",
                    # 前方不可是數字或「-」：避免從分隔號後面重新起算，把超長號碼的尾段誤認為帳號
                    r"(?<![\d-])\d{3}[-\s]?\d{10,14}(?![\d-])",
                    0.7,
                )
            ],
        )

    def analyze(
        self,
        text: str,
        entities: list[str],
        nlp_artifacts: Any = None,
        regex_flags: int | None = None,
    ) -> list[RecognizerResult]:
        results = super().analyze(text, entities, nlp_artifacts, regex_flags)
        return [
            result
            for result in results
            if self._CONTEXT.search(
                text[max(0, result.start - 10) : min(len(text), result.end + 10)]
            )
        ]


class TWAddressRecognizer(PatternRecognizer):
    """辨識含路街門牌的台灣地址，省略縣市時要求附近有地址語境。"""

    _CITY = re.compile(
        r"^(?:(?:臺|台)灣省)?(?:臺北市|台北市|新北市|桃園市|臺中市|台中市|"
        r"臺南市|台南市|高雄市|基隆市|新竹市|嘉義市|(?:宜蘭|新竹|苗栗|彰化|"
        r"南投|雲林|嘉義|屏東|花蓮|臺東|台東|澎湖|金門|連江)縣)"
    )
    _CONTEXT = re.compile(r"地址|住址|居住|住|寄到|寄至")
    _CONTEXT_PREFIX = re.compile(r"(?:地址|住址|居住|住(?:在)?|寄到|寄至)[：:\s]*")

    def __init__(self) -> None:
        number = r"[一二三四五六七八九十百千零〇\d]+"
        city = (
            r"(?:(?:臺|台)灣省)?(?:臺北市|台北市|新北市|桃園市|臺中市|台中市|臺南市|台南市|"
            r"高雄市|基隆市|新竹市|嘉義市|(?:宜蘭|新竹|苗栗|彰化|南投|雲林|嘉義|屏東|"
            r"花蓮|臺東|台東|澎湖|金門|連江)縣)"
        )
        pattern = (
            rf"(?:{city})?"
            rf"(?:[\u4e00-\u9fff]{{1,8}}(?:區|鄉|鎮|市))?"
            rf"(?:[\u4e00-\u9fff\d]{{1,20}}(?:路|街|大道)(?:{number}段)?"
            rf"(?:{number}巷)?|[\u4e00-\u9fff\d]{{1,20}}巷)"
            rf"(?:{number}弄)?{number}號"
        )
        super().__init__(
            supported_entity="TW_ADDRESS",
            supported_language="zh",
            context=["地址", "住址", "居住"],
            patterns=[Pattern("台灣地址", pattern, 0.75)],
        )

    def analyze(
        self,
        text: str,
        entities: list[str],
        nlp_artifacts: Any = None,
        regex_flags: int | None = None,
    ) -> list[RecognizerResult]:
        results = super().analyze(text, entities, nlp_artifacts, regex_flags)
        accepted: list[RecognizerResult] = []
        for result in results:
            matched = text[result.start : result.end]
            nearby = text[max(0, result.start - 8) : min(len(text), result.end + 2)]
            if self._CITY.match(matched):
                accepted.append(result)
                continue
            prefix = self._CONTEXT_PREFIX.search(matched)
            if prefix is not None:
                result.start += prefix.end()
                accepted.append(result)
            elif self._CONTEXT.search(nearby):
                accepted.append(result)
        return accepted


def create_tw_recognizers() -> list[PatternRecognizer]:
    """建立供 Presidio registry 註冊的全部台灣辨識器。"""
    return [
        TWIDNumberRecognizer(),
        TWMobileRecognizer(),
        TWPhoneRecognizer(),
        TWUBNRecognizer(),
        BankAccountRecognizer(),
        TWAddressRecognizer(),
    ]
