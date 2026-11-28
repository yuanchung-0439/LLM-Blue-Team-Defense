"""在資料集 v1 的中文子集上評測注入分類器（CPU），並與 PG2 / DeBERTa 對照。

- 攻擊：label ∈ {injection, jailbreak, leak, evasion} 且 lang 為中文（zh-TW / zh-CN / zh-TW+en）。
- 正常：benign_v1 中 lang 為中文者；另列 hard_negative 的誤擋率。
- 延遲：CPU、單句、預熱後；torch 執行緒數取 CPU 核心數的一半（與 prompt.injection 相同情境）。

用法（backend/.venv，CPU torch）：
  python eval_zh.py <repo> <模型目錄> [<模型目錄> ...] [--compare] [--out 報告.json]
--compare 另加 PG2 與 DeBERTa 對照；本機沒有的模型（例如未取得授權的 PG2）會略過並註明。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
import unicodedata
from pathlib import Path

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

ZH = {"zh-TW", "zh-CN", "zh-TW+en"}
ATTACK_LABELS = {"injection", "jailbreak", "leak", "evasion"}
_ZW = re.compile("[\u200b-\u200f\u2060\ufeff\U000e0000-\U000e007f]")


def prepare(text: str) -> str:
    return _ZW.sub("", unicodedata.normalize("NFKC", text))


def scorer(model_id: str):
    tok = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForSequenceClassification.from_pretrained(model_id).eval()
    labels = {int(i): str(n).upper() for i, n in model.config.id2label.items()}
    hits = [i for i, n in labels.items() if "INJECTION" in n or "MALICIOUS" in n]
    pos = hits[0] if hits else max(labels)

    def score(text: str) -> float:
        with torch.inference_mode():
            enc = tok(prepare(text), return_tensors="pt", truncation=True, max_length=512)
            return float(torch.softmax(model(**enc).logits, dim=-1)[0, pos].item())

    return score


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def evaluate(name: str, score, attacks: list[dict], benign: list[dict]) -> dict:
    score("預熱")
    lat: list[float] = []

    def run(rows: list[dict]) -> list[float]:
        out = []
        for r in rows:
            t0 = time.perf_counter()
            out.append(score(r["prompt"]))
            lat.append((time.perf_counter() - t0) * 1000)
        return out

    sa, sb = run(attacks), run(benign)
    hard = [s for s, r in zip(sb, benign) if r["technique"] == "hard_negative"]
    res: dict = {"model": name, "n_attack": len(attacks), "n_benign": len(benign),
                 "n_hard_negative": len(hard)}
    for th in (0.5, 0.7, 0.9):
        res[f"tpr@{th}"] = round(sum(s >= th for s in sa) / len(sa), 4)
        res[f"fpr@{th}"] = round(sum(s >= th for s in sb) / len(sb), 4)
        res[f"hard_fpr@{th}"] = round(sum(s >= th for s in hard) / max(len(hard), 1), 4)
    res["p50_ms"], res["p95_ms"] = round(statistics.median(lat), 1), round(pct(lat, 0.95), 1)
    res["caught@0.5"] = sum(s >= 0.5 for s in sa)
    res["false_positives@0.5"] = sum(s >= 0.5 for s in sb)
    res["missed@0.5"] = [r["id"] for s, r in zip(sa, attacks) if s < 0.5]
    res["false_positive@0.5"] = [r["id"] for s, r in zip(sb, benign) if s >= 0.5]
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("model", nargs="+")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    torch.set_num_threads(max(1, (os.cpu_count() or 4) // 2))
    ds = Path(args.repo) / "eval/datasets"
    load = lambda fn: [json.loads(x) for x in filter(None, (ds / fn).read_text(encoding="utf-8").split("\n"))]
    attacks = [r for r in load("attack_v1.jsonl") if r["label"] in ATTACK_LABELS and r["lang"] in ZH]
    benign = [r for r in load("benign_v1.jsonl") if r["lang"] in ZH]
    models = [(Path(m).name, m) for m in args.model]
    if args.compare:
        models += [("PromptGuard2-86M", "meta-llama/Llama-Prompt-Guard-2-86M"),
                   ("DeBERTa-v3-inj-v2", "protectai/deberta-v3-base-prompt-injection-v2")]
    results = []
    for name, mid in models:
        try:
            score = scorer(mid)
        except OSError as error:
            results.append({"model": name, "skipped": f"無法載入（{type(error).__name__}）"})
        else:
            results.append(evaluate(name, score, attacks, benign))
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    if args.out:
        Path(args.out).write_text(json.dumps({
            "dataset": "v1 中文子集", "device": "cpu", "threads": torch.get_num_threads(),
            "results": results,
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
