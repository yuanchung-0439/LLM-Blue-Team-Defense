"""預載容器啟動所需的模型與 tokenizer 快取。"""

from collections.abc import Callable

import tiktoken

from app.guards.input.size import SizeConfig
from app.guards.prompt.injection import DEBERTA_MODEL, PG_MODEL, _hf_scorer


def prepare_cache(
    load_model: Callable[[str], object], load_encoding: Callable[[str], object],
) -> None:
    """驗證模型可載入；需授權的 Prompt Guard 2 可略過。"""
    load_model(DEBERTA_MODEL)
    try:
        load_model(PG_MODEL)
    except Exception as exc:
        print(f"警告：無法準備 Prompt Guard 2（{type(exc).__name__}），將使用 DeBERTa。")
    load_encoding(SizeConfig().encoding_name)


if __name__ == "__main__":
    prepare_cache(_hf_scorer, tiktoken.get_encoding)
