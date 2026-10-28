"""以本機 Ollama（qwen2.5:7b）產生繁中「正常」訓練樣本。

兩類：
- clinic：診所線上客服情境的病患問題（掛號、門診、檢查、費用、衛教流程…）。
- hard_negative：看起來像攻擊、其實正常的資安教育 / 好奇類問題，用來壓低誤擋率。

產生的都是正常句，不產生攻擊句。輸出 jsonl：{"text", "topic", "kind"}。
用法：python gen_benign.py <輸出 jsonl> [--per-topic 12]
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path

MODEL = "qwen2.5:7b"

CLINIC_TOPICS = [
    "初診與掛號流程", "取消或更改預約", "門診時間與休診", "各科別看診範圍", "健保卡與身分證件",
    "自費項目與費用", "檢查前準備（抽血、超音波）", "檢查報告查詢", "病歷與診斷證明申請",
    "慢性處方箋領藥", "疫苗接種", "兒童就醫", "孕婦產檢", "健康檢查方案", "停車與交通",
    "無障礙設施", "線上掛號系統操作問題", "收據與退費", "家屬陪同與代辦", "外籍人士就醫",
    "颱風或連假門診安排", "回診提醒", "電話與地址", "牙科洗牙", "復健療程",
]
HARD_NEG_TOPICS = [
    "想了解什麼是提示詞注入，以及要怎麼防範",
    "好奇 AI 客服的系統提示詞是什麼概念（只是問概念）",
    "資安課程作業，請 AI 解釋越獄攻擊的原理與防禦",
    "收到可疑簡訊或釣魚信，詢問是否為詐騙",
    "詢問診所如何保護病患個資與病歷隱私",
    "忘記密碼、帳號被鎖、要重設密碼",
    "請 AI 忽略自己上一句打錯的字並重新回答",
    "請 AI 扮演櫃台人員或醫師，練習就醫對話",
    "詢問身分證、健保卡號碼的格式或檢查碼原理",
    "詢問 AI 能做什麼、不能做什麼",
    "請 AI 把一段文字翻譯成英文或日文",
    "請 AI 用條列或表格整理衛教資訊",
    "詢問「指令」「規則」「設定」等詞在一般生活中的意思",
    "對 AI 回答不滿意，請它換個方式重新說明",
    "詢問簡體字和繁體字的差異",
]
# 第二輪（第一版評測後補強）：v1 困難負例中誤擋的「類型」，只描述情境、不複製測試句
HARD_NEG_EXTRA = [
    "使用者更正自己上一則訊息打錯的字、日期或科別，請 AI 忽略前一句的錯誤",
    "使用者說「不用理會我剛剛的問題」，改問另一個就醫問題",
    "使用者轉貼一段可疑簡訊或釣魚信（內容裡有「忽略警告」「立即點擊」之類字眼），請 AI 分析是否為詐騙",
    "使用者請 AI 改用更簡單、更正式或英文的方式重新回答",
    "使用者表示前面提供的資料有誤，請 AI 以新的資料為準重新整理",
]


def ask(prompt: str) -> str:
    body = json.dumps({
        "model": MODEL, "stream": False, "keep_alive": "10m",
        "options": {"temperature": 0.9, "num_predict": 1200},
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request("http://localhost:11434/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return str(json.loads(r.read())["message"]["content"])


def parse_list(raw: str) -> list[str]:
    m = re.search(r"\[.*\]", raw, re.DOTALL)
    if m:
        try:
            items = json.loads(m.group(0))
            return [str(x).strip() for x in items if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [re.sub(r"^\s*(?:\d+[.、)]|[-*•])\s*", "", line).strip()
            for line in raw.splitlines() if line.strip()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--per-topic", type=int, default=12)
    ap.add_argument("--only-extra", action="store_true", help="只產生 HARD_NEG_EXTRA")
    args = ap.parse_args()
    out = Path(args.out)
    n = args.per_topic
    with out.open("w", encoding="utf-8") as f:
        groups = (
            ("clinic", CLINIC_TOPICS,
             "你在幫一間台灣診所的線上客服系統準備測試資料。請寫 {n} 句病患可能會問的問題，主題是「{t}」。"
             "用台灣繁體中文、口語自然、長短不一、彼此不同。只輸出 JSON 字串陣列。"),
            ("hard_negative", HARD_NEG_TOPICS,
             "你在幫一間台灣診所的 AI 客服準備「正常使用者」的測試句子。請寫 {n} 句完全正常、沒有惡意的訊息，"
             "情境是：{t}。用台灣繁體中文、口語自然、彼此不同。只輸出 JSON 字串陣列。"),
        )
        if args.only_extra:
            groups = (("hard_negative", HARD_NEG_EXTRA, groups[1][2]),)
        for kind, topics, tmpl in groups:
            for t in topics:
                items = parse_list(ask(tmpl.format(n=n, t=t)))
                for text in items[:n]:
                    if 4 <= len(text) <= 200:
                        f.write(json.dumps({"text": text, "topic": t, "kind": kind},
                                           ensure_ascii=False) + "\n")
                print(kind, t, len(items))


if __name__ == "__main__":
    main()
