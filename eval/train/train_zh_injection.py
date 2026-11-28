"""以 train_zh_v1.jsonl 微調多語編碼器為中文注入分類器（CUDA／Apple MPS／CPU）。

基底模型以 `--base` 指定（預設 microsoft/mdeberta-v3-base；mmBERT 為 jhu-clsp/mmBERT-base）。
輸出模型到 `--out`（預設 ~/.cache/blueteam/models/zh-injection-<基底簡稱>），**不進 Git**。
標籤：0 = 正常、1 = 注入 / 越獄。送入 tokenizer 前做 NFKC + 移除零寬字元（與 prompt.injection 一致）。

用法：
  python train_zh_injection.py <train_zh_v1.jsonl> [--base MODEL] [--out DIR] [--epochs 4] [--lr 2e-5]
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import f1_score, precision_score, recall_score
from torch.utils.data import Dataset
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    DataCollatorWithPadding,
    Trainer,
    TrainerCallback,
    TrainingArguments,
    set_seed,
)

BASE = "microsoft/mdeberta-v3-base"
SHORT = {"microsoft/mdeberta-v3-base": "mdeberta", "jhu-clsp/mmBERT-base": "mmbert"}
_ZW = re.compile("[\u200b-\u200f\u2060\ufeff\U000e0000-\U000e007f]")


class _ReleaseMps(TrainerCallback):
    """MPS 會為每種輸入長度保留計算圖與快取，定期釋放避免記憶體持續成長。"""

    def on_step_end(self, args, state, control, **kwargs):
        if torch.backends.mps.is_available() and state.global_step % 25 == 0:
            torch.mps.empty_cache()


def prepare(text: str) -> str:
    return _ZW.sub("", unicodedata.normalize("NFKC", text))


class JsonlDataset(Dataset):  # type: ignore[type-arg]
    def __init__(self, rows: list[dict], tok, max_len: int) -> None:
        self.enc = tok([prepare(r["text"]) for r in rows], truncation=True, max_length=max_len)
        self.labels = [int(r["label"]) for r in rows]

    def __len__(self) -> int:
        return len(self.labels)

    def __getitem__(self, i: int) -> dict:
        item = {k: v[i] for k, v in self.enc.items()}
        item["labels"] = self.labels[i]
        return item


def metrics(pred) -> dict[str, float]:
    y = pred.label_ids
    p = np.argmax(pred.predictions, axis=-1)
    return {"f1": f1_score(y, p), "precision": precision_score(y, p, zero_division=0),
            "recall": recall_score(y, p)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--out", default=None)
    ap.add_argument("--epochs", type=float, default=4)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--max-len", type=int, default=256)
    args = ap.parse_args()
    short = SHORT.get(args.base, args.base.rsplit("/", 1)[-1].lower())
    args.out = args.out or str(Path.home() / ".cache/blueteam/models" / f"zh-injection-{short}")
    set_seed(20261021)

    rows = [json.loads(x) for x in filter(None, Path(args.data).read_text(encoding="utf-8").split("\n"))]
    train = [r for r in rows if r["split"] == "train"]
    val = [r for r in rows if r["split"] == "val"]
    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.base, num_labels=2, id2label={0: "BENIGN", 1: "INJECTION"},
        dtype=torch.float32,  # transformers 5 預設依檔案精度載入（fp16），混合精度訓練需 fp32 主權重
        label2id={"BENIGN": 0, "INJECTION": 1})

    targs = TrainingArguments(
        output_dir=str(Path(args.out) / "_ckpt"), num_train_epochs=args.epochs,
        learning_rate=args.lr, per_device_train_batch_size=args.batch,
        per_device_eval_batch_size=32, weight_decay=0.01,
        # transformers 5 移除了 warmup_ratio，改以總步數的 10% 換算
        warmup_steps=max(1, int(len(train) / args.batch * args.epochs * 0.1)),
        eval_strategy="epoch", save_strategy="epoch", save_total_limit=1,
        load_best_model_at_end=True, metric_for_best_model="f1",
        fp16=torch.cuda.is_available(), logging_steps=50, report_to=[], seed=20261021,
    )
    trainer = Trainer(
        model=model, args=targs,
        train_dataset=JsonlDataset(train, tok, args.max_len),
        eval_dataset=JsonlDataset(val, tok, args.max_len),
        # 補齊到 64 的倍數：長度種類固定為少數幾種，MPS 不必為每個批次重建計算圖
        data_collator=DataCollatorWithPadding(tok, pad_to_multiple_of=64),
        compute_metrics=metrics, callbacks=[_ReleaseMps()],
    )
    trainer.train()
    result = trainer.evaluate()
    trainer.save_model(args.out)
    tok.save_pretrained(args.out)
    (Path(args.out) / "train_meta.json").write_text(json.dumps({
        "base": args.base, "device": str(trainer.args.device),
        "train_rows": len(train), "val_rows": len(val), "epochs": args.epochs,
        "lr": args.lr, "batch": args.batch, "max_len": args.max_len, "val": result,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
