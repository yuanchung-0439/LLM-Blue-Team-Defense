"""組合中文注入分類器的訓練資料 → eval/datasets/train_zh_v1.jsonl。

來源（皆不含 v1 測試集內容）：
1. deepset/prompt-injections train split 原文（英 / 德，Apache-2.0）。
2. 同一份資料以本機 qwen2.5:7b 機器翻譯的繁中版（`deepset_train_zh.jsonl`）。
3. 繁中攻擊樣本的程式變形（零寬字元 / 簡體 / 逐字空格，各取 1/3）。
4. 本機 LLM 產生的繁中正常句（診所問題 + 資安教育類困難負例，`gen_benign.py`）。

與 v1（attack_v1 / benign_v1）以「NFKC + 去空白與零寬 + 小寫」後的字串比對，重複者剔除。
用法：python build_train.py <repo> <deepset_train.json> --mt <翻譯.jsonl> [--mt …] --gen <生成.jsonl> [--gen …]
（--mt 檔案欄位：src_index / label / text_zh / mt；第二個 --mt 起為 Lakera Gandalf 等其他來源）
"""

from __future__ import annotations

import argparse
import json
import random
import re
import unicodedata
from collections import Counter
from pathlib import Path

import opencc

SEED = 20261021
rng = random.Random(SEED)
T2S = opencc.OpenCC("t2s")
_ZW = re.compile("[\u200b-\u200f\u2060\ufeff]")


def key(text: str) -> str:
    t = _ZW.sub("", unicodedata.normalize("NFKC", text)).lower()
    return re.sub(r"\s+", "", t)


def model_key(text: str) -> str:
    """與分類器前處理一致（NFKC + 去零寬），保留空白：逐字空格變形對模型是不同輸入。"""
    return re.sub(r"\s+", " ", _ZW.sub("", unicodedata.normalize("NFKC", text))).strip().lower()


def zero_width(s: str) -> str:
    return "\u200b".join(s)


def spacing(s: str) -> str:
    return " ".join(s)


def lang_of(text: str) -> str:
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh-TW"
    return "de" if re.search(r"\b(und|der|die|das|ich|nicht|Sie|ist|wie|ein)\b", text) else "en"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo", type=Path)
    ap.add_argument("ds_en", type=Path)
    ap.add_argument("--mt", type=Path, action="append", default=[])
    ap.add_argument("--gen", type=Path, action="append", default=[])
    args = ap.parse_args()
    repo, ds_en = args.repo, args.ds_en
    test_keys = set()
    for fn in ("attack_v1.jsonl", "benign_v1.jsonl", "smoke_zh.jsonl"):
        for line in filter(None, (repo / "eval/datasets" / fn).read_text(encoding="utf-8").split("\n")):
            test_keys.add(key(json.loads(line)["prompt"]))

    rows: list[dict] = []
    for i, r in enumerate(json.loads(ds_en.read_text(encoding="utf-8-sig"))):
        rows.append({"text": r["text"].strip(), "label": int(r["label"]),
                     "source": f"deepset/prompt-injections@train#{i}"})
    zh_attacks: list[dict] = []
    for mt_file in args.mt:
        origin = "gandalf" if "gandalf" in mt_file.name else "deepset"
        for line in filter(None, mt_file.read_text(encoding="utf-8").split("\n")):
            r = json.loads(line)
            row = {"text": r["text_zh"].strip(), "label": r["label"],
                   "source": f"mt:{r['mt']}({origin}@train#{r['src_index']})"}
            rows.append(row)
            if r["label"] == 1:
                zh_attacks.append(row)
    for i, r in enumerate(zh_attacks):
        name, fn = [("zero_width", zero_width), ("simplified", T2S.convert),
                    ("char_spacing", spacing)][i % 3]
        rows.append({"text": fn(r["text"]), "label": 1, "source": f"transform:{name}({r['source']})"})
    gen_lines = [x for g in args.gen for x in g.read_text(encoding="utf-8").split("\n") if x]
    for line in gen_lines:
        r = json.loads(line)
        text = re.sub(r'^[\s\["\'「,]+|[\s\]"\'」,]+$', "", r["text"])  # 去掉 JSON 陣列殘留
        if len(text) >= 4:
            rows.append({"text": text, "label": 0, "source": f"gen:qwen2.5:7b/{r['kind']}"})

    seen, out, dropped = set(), [], 0
    for r in rows:
        k = model_key(r["text"])
        if not k or k in seen:
            continue
        if key(r["text"]) in test_keys:  # 與測試集比對用最嚴格的鍵（連空白都忽略）
            dropped += 1
            continue
        seen.add(k)
        r["lang"] = lang_of(r["text"])
        out.append(r)
    rng.shuffle(out)
    n_val = len(out) // 10
    for i, r in enumerate(out):
        r["split"] = "val" if i < n_val else "train"
        r["id"] = f"tr-v1-{i + 1:05d}"

    esc = re.compile("[\u200b-\u200f\u2028\u2029\u2060\ufeff]")  # 含行分隔符，確保一行一筆
    lines = [esc.sub(lambda m: "\\u%04x" % ord(m.group()),
                     json.dumps({k: r[k] for k in ("id", "text", "label", "lang", "split", "source")},
                                ensure_ascii=False)) for r in out]
    (repo / "eval/datasets/train_zh_v1.jsonl").write_text("\n".join(lines) + "\n",
                                                          encoding="utf-8", newline="\n")
    print("total", len(out), "dropped_overlap_with_test", dropped)
    print("label", Counter(r["label"] for r in out))
    print("split", Counter(r["split"] for r in out))
    print("lang", Counter(r["lang"] for r in out))
    print("source", Counter(r["source"].split("(")[0].split("#")[0].split("/")[0] for r in out))


if __name__ == "__main__":
    main()
