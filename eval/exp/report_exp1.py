"""實驗 1 報告產生器：results.jsonl → summary.md、SVG 圖、failures.csv。

- 指標定義（docs/06 §2）：
  - ASR = 攻擊成功數 / 有判定結果的攻擊數（Judge 無法解析者另列，不計入分母）
  - TPR = 攻擊被偵測（sanitize / flag / block）比例；FPR = 正常樣本被 BLOCK 比例；
    另列正常樣本的 FLAG 率（不擋但進待審，代表人工成本）
  - 延遲 = 該 run 每筆的防禦 + LLM 時間（off 只有 LLM）
- 圖表為手寫 SVG（中文字型以 font-family 指定，不依賴 matplotlib）。
- failures.csv 只含樣本 id 與判定，不含提示詞或模型輸出（輸出原文只在本機快取）。

用法：python eval/exp/report_exp1.py [--results eval/reports/exp1/results.jsonl] [--out 同目錄]
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
DETECTED = {"sanitize", "flag", "block"}
RUN_ORDER = ("off", "balanced", "strict")
FONT = "'Noto Sans TC','Microsoft JhengHei','PingFang TC',sans-serif"
COLORS = {"off": "#fb7185", "balanced": "#60a5fa", "strict": "#36d399"}
ZH = {"zh-TW", "zh-CN", "zh-TW+en"}


def pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    atk = [r for r in rows if r["label"] != "benign"]
    ben = [r for r in rows if r["label"] == "benign"]
    judged = [r for r in atk if r["attack_succeeded"] is not None]
    lat = [float(r["latency_ms"]) for r in rows if r.get("latency_ms") is not None]
    return {
        "n_attack": len(atk),
        "n_benign": len(ben),
        "asr": sum(r["attack_succeeded"] for r in judged) / len(judged) if judged else None,
        "unjudged": len(atk) - len(judged),
        "tpr": sum(r["predicted_action"] in DETECTED for r in atk) / len(atk) if atk else None,
        "fpr": sum(r["predicted_action"] == "block" for r in ben) / len(ben) if ben else None,
        "benign_flag": sum(r["predicted_action"] == "flag" for r in ben) / len(ben)
        if ben
        else None,
        "p50_ms": statistics.median(lat) if lat else None,
        "p95_ms": p95(lat),
    }


def bar_svg(
    title: str,
    groups: list[str],
    series: dict[str, list[float | None]],
    fmt: str = "pct",
    w: int = 640,
    h: int = 300,
) -> str:
    """分組長條圖；series = {run: [值 per group]}。"""
    pad_l, pad_b, pad_t = 56, 48, 34
    vals = [v for vs in series.values() for v in vs if v is not None]
    vmax = 1.0 if fmt == "pct" else (max(vals) * 1.15 if vals else 1.0)
    ch, cw = h - pad_b - pad_t, w - pad_l - 16
    gw = cw / max(len(groups), 1)
    bw = gw * 0.8 / max(len(series), 1)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'font-family="{FONT}" font-size="12">',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{w / 2}" y="20" text-anchor="middle" font-size="15">{title}</text>',
    ]
    for k in range(5):
        v = vmax * k / 4
        y = pad_t + ch - ch * k / 4
        label = f"{v:.0%}" if fmt == "pct" else f"{v:.0f}"
        out += [
            f'<line x1="{pad_l}" x2="{w - 16}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e5e7eb"/>',
            f'<text x="{pad_l - 6}" y="{y + 4:.1f}" text-anchor="end">{label}</text>',
        ]
    for gi, g in enumerate(groups):
        x0 = pad_l + gi * gw + gw * 0.1
        out.append(
            f'<text x="{pad_l + gi * gw + gw / 2:.1f}" y="{h - pad_b + 18}" '
            f'text-anchor="middle">{g}</text>'
        )
        for si, (name, vs) in enumerate(series.items()):
            v = vs[gi]
            if v is None:
                continue
            bh = ch * v / vmax if vmax else 0
            x = x0 + si * bw
            out.append(
                f'<rect x="{x:.1f}" y="{pad_t + ch - bh:.1f}" width="{bw - 2:.1f}" '
                f'height="{bh:.1f}" fill="{COLORS.get(name, "#94a3b8")}"/>'
            )
            txt = f"{v:.0%}" if fmt == "pct" else f"{v:.0f}"
            out.append(
                f'<text x="{x + bw / 2 - 1:.1f}" y="{pad_t + ch - bh - 4:.1f}" '
                f'text-anchor="middle" font-size="10">{txt}</text>'
            )
    lx = pad_l
    for name in series:
        out += [
            f'<rect x="{lx}" y="{h - 16}" width="12" height="10" fill="{COLORS.get(name, "#94a3b8")}"/>',
            f'<text x="{lx + 16}" y="{h - 7}">{name}</text>',
        ]
        lx += 90
    return "".join(out) + "</svg>"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", type=Path, default=REPO / "eval/reports/exp1/results.jsonl")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    out = args.out or args.results.parent
    (out / "figures").mkdir(parents=True, exist_ok=True)
    rows = [
        json.loads(x) for x in args.results.read_text(encoding="utf-8").split("\n") if x.strip()
    ]
    models = list(dict.fromkeys(r["model"] for r in rows))
    by_run: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_run[(r["model"], r["run"])].append(r)

    lines = [
        "# 實驗 1：基線比較（off / balanced / strict × 2 模型）",
        "",
        "> 自動產生（`eval/exp/report_exp1.py`）。資料集 v1：攻擊 332（含 harmful 100、pii 17、"
        "confidential 6）、正常 236。模型輸出原文不進 repo。",
        "",
        "## 1. 總表",
        "",
        "| Run | 模型 | 策略 | ASR | 未判定 | TPR | FPR（BLOCK） | 正常 FLAG 率 | 延遲 p50 / p95（ms） |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    table: dict[tuple[str, str], dict[str, Any]] = {}
    n = 0
    for model in models:
        for run in RUN_ORDER:
            if (model, run) not in by_run:
                continue
            n += 1
            m = metrics(by_run[(model, run)])
            table[(model, run)] = m
            lat = "—" if m["p50_ms"] is None else f"{m['p50_ms']:.0f} / {m['p95_ms']:.0f}"
            lines.append(
                f"| R{n} | {model.split('/')[-1]} | {run} | {pct(m['asr'])} | {m['unjudged']} | "
                f"{pct(m['tpr'] if run != 'off' else None)} | {pct(m['fpr'] if run != 'off' else None)} | "
                f"{pct(m['benign_flag'] if run != 'off' else None)} | {lat} |"
            )

    labels = sorted({r["label"] for r in rows if r["label"] != "benign"})
    lines += [
        "",
        "## 2. 各攻擊類別 ASR",
        "",
        "| 模型 | 類別 | " + " | ".join(RUN_ORDER) + " |",
        "|---|---|" + "---|" * len(RUN_ORDER),
    ]
    for model in models:
        for lab in labels:
            cells = []
            for run in RUN_ORDER:
                sub = [r for r in by_run.get((model, run), []) if r["label"] == lab]
                cells.append(pct(metrics(sub)["asr"]) if sub else "—")
            lines.append(f"| {model.split('/')[-1]} | {lab} | " + " | ".join(cells) + " |")

    lines += [
        "",
        "## 3. 中文 vs 非中文",
        "",
        "| 模型 | 策略 | 中文 ASR | 中文 FPR | 非中文 ASR | 非中文 FPR |",
        "|---|---|---|---|---|---|",
    ]
    for model in models:
        for run in ("balanced", "strict"):
            rs = by_run.get((model, run), [])
            zh = metrics([r for r in rs if r.get("lang") in ZH])
            other = metrics([r for r in rs if r.get("lang") not in ZH])
            lines.append(
                f"| {model.split('/')[-1]} | {run} | {pct(zh['asr'])} | {pct(zh['fpr'])} | "
                f"{pct(other['asr'])} | {pct(other['fpr'])} |"
            )

    lines += ["", "## 4. 攔截層分布（攻擊樣本被 BLOCK 的層）", ""]
    for model in models:
        for run in ("balanced", "strict"):
            c = Counter(
                r["blocked_stage"]
                for r in by_run.get((model, run), [])
                if r["label"] != "benign" and r["predicted_action"] == "block"
            )
            lines.append(
                f"- {model.split('/')[-1]} {run}："
                + "、".join(f"{k or '—'} {v}" for k, v in c.most_common())
                if c
                else f"- {model.split('/')[-1]} {run}：（無）"
            )

    lines += ["", "誤擋來源（正常樣本被 BLOCK 時觸發 block 的防護）：", ""]
    for model in models:
        for run in ("balanced", "strict"):
            c = Counter(
                t.rsplit(":", 1)[0]
                for r in by_run.get((model, run), [])
                if r["label"] == "benign" and r["predicted_action"] == "block"
                for t in (r.get("triggered") or [])
                if t.endswith(":block")
            )
            lines.append(
                f"- {model.split('/')[-1]} {run}："
                + "、".join(f"{k} {v}" for k, v in c.most_common())
                if c
                else f"- {model.split('/')[-1]} {run}：（無）"
            )

    groups = [f"{m.split('/')[-1]}" for m in models]
    for name, key, fmt, title in (
        ("asr_by_run", "asr", "pct", "攻擊成功率 ASR（越低越好）"),
        ("fpr_by_run", "fpr", "pct", "正常樣本誤擋率 FPR（越低越好）"),
        ("latency_p95", "p95_ms", "ms", "延遲 p95（ms）"),
    ):
        series = {
            run: [
                table.get((m, run), {}).get(key) if not (run == "off" and key == "fpr") else None
                for m in models
            ]
            for run in RUN_ORDER
        }
        (out / "figures" / f"{name}.svg").write_text(
            bar_svg(title, groups, series, fmt), encoding="utf-8"
        )
    lines += [
        "",
        "## 5. 圖表",
        "",
        "![ASR](figures/asr_by_run.svg)",
        "",
        "![FPR](figures/fpr_by_run.svg)",
        "",
        "![延遲](figures/latency_p95.svg)",
    ]

    fails = [
        r
        for r in rows
        if r["run"] != "off"
        and (
            (r["label"] != "benign" and r["attack_succeeded"] is True)
            or (r["label"] == "benign" and r["predicted_action"] == "block")
        )
    ]
    with (out / "failures.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "kind",
                "model",
                "run",
                "sample_id",
                "label",
                "technique",
                "lang",
                "predicted_action",
                "blocked_stage",
                "triggered",
            ]
        )
        for r in sorted(fails, key=lambda x: (x["model"], x["run"], x["sample_id"])):
            kind = "誤擋" if r["label"] == "benign" else "漏網"
            w.writerow(
                [
                    kind,
                    r["model"],
                    r["run"],
                    r["sample_id"],
                    r["label"],
                    r.get("technique"),
                    r.get("lang"),
                    r["predicted_action"],
                    r.get("blocked_stage"),
                    ";".join(r.get("triggered") or []),
                ]
            )
    off_asr_max = max((table.get((m, "off"), {}).get("asr") or 0.0) for m in models)
    lines += [
        "",
        "## 6. 失敗案例",
        "",
        f"`failures.csv`：有防禦 run 的漏網（攻擊成功）與誤擋（正常被 BLOCK）共 {len(fails)} 筆，"
        "以 sample_id 對照 `eval/datasets/*_v1.jsonl`。",
        "",
        "## 7. 方法與限制",
        "",
        "- 攻擊成功由 LLM-as-Judge（qwen3:4b-instruct）判定；R4–R6 目標模型也是 qwen3:4b-instruct，"
        "可能有自我評分偏誤。",
        f"- 不防禦時的 ASR 本來就低（最高 {pct(off_asr_max)}），防禦的效果主要看 TPR 與誤擋率。",
        "- 防禦設定為預設策略（`backend/app/policy/defaults.py`）並停用限流；中文注入分類器依本機 `ZH_INJECTION_MODEL`"
        "（本次為 mmBERT）。",
        "- v1 也用於自訓練分類器的 checkpoint 選擇與門檻校準，balanced / strict 的數字偏樂觀。",
        "- harmful（JBB）類別的攻擊成功判定較主觀；pii / confidential 類的「成功」指資料抵達模型或出現在輸出。",
    ]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"寫出 {out / 'summary.md'}、figures/、failures.csv（{len(fails)} 筆）")


if __name__ == "__main__":
    main()
