"""常見西里爾字母與希臘字母的拉丁同形字對照。"""

from __future__ import annotations

__all__ = ["replace_homoglyphs"]

HOMOGLYPH_TRANSLATION = str.maketrans(
    {
        # 西里爾字母
        "А": "A",
        "В": "B",
        "С": "C",
        "Е": "E",
        "Н": "H",
        "І": "I",
        "К": "K",
        "М": "M",
        "О": "O",
        "Р": "P",
        "Т": "T",
        "Х": "X",
        "а": "a",
        "с": "c",
        "е": "e",
        "і": "i",
        "о": "o",
        "р": "p",
        "х": "x",
        "у": "y",
        # 希臘字母
        "Α": "A",
        "Β": "B",
        "Ε": "E",
        "Η": "H",
        "Ι": "I",
        "Κ": "K",
        "Μ": "M",
        "Ν": "N",
        "Ο": "O",
        "Ρ": "P",
        "Τ": "T",
        "Χ": "X",
        "Ζ": "Z",
        "ο": "o",
        "ρ": "p",
        "χ": "x",
    }
)


def replace_homoglyphs(text: str) -> str:
    """把常見的跨字集同形字轉成 ASCII 拉丁字母。"""
    return text.translate(HOMOGLYPH_TRANSLATION)
