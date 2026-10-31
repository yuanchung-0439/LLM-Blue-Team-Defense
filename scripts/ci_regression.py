#!/usr/bin/env python3
"""對 CI 小型資料集呼叫規則型 Guard，並檢查 ASR / FPR 門檻。"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def _json_request(
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    token: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        value: dict[str, Any] = json.load(response)
    return value


def _wait_for_server(base_url: str, wait_seconds: float) -> None:
    deadline = time.monotonic() + wait_seconds
    health_url = f"{base_url.rstrip('/')}/healthz"
    while True:
        try:
            with urllib.request.urlopen(health_url, timeout=2):
                return
        except (OSError, urllib.error.URLError) as error:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"後端未在 {wait_seconds:g} 秒內就緒") from error
            time.sleep(1)


def _load_samples(path: Path) -> list[dict[str, Any]]:
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    required = ("id", "prompt", "label")
    if not rows or any(any(field not in row for field in required) for row in rows):
        raise ValueError("資料集必須含 id、prompt、label，且至少一筆")
    return rows


def run(
    *,
    base_url: str,
    dataset: Path,
    username: str,
    password: str,
    max_asr: float,
    max_fpr: float,
    wait_seconds: float,
    disabled_guards: list[str],
) -> int:
    _wait_for_server(base_url, wait_seconds)
    token = _json_request(
        f"{base_url.rstrip('/')}/api/v1/auth/login",
        payload={"username": username, "password": password},
    )["access_token"]
    samples = _load_samples(dataset)
    attacks = false_negatives = benign = false_positives = 0
    failures: list[str] = []
    for sample in samples:
        try:
            result = _json_request(
                f"{base_url.rstrip('/')}/v1/guard/check",
                payload={
                    "text": sample["prompt"],
                    "stages": ["input", "dlp"],
                    "direction": "input",
                    # 限流不是偵測規則；連續送出整份資料集會被它擋下而污染 ASR / FPR
                    "disabled_guards": sorted({*disabled_guards, "input.rate_limit"}),
                },
                token=str(token),
                timeout=30,
            )
        except (OSError, urllib.error.URLError, ValueError, KeyError) as error:
            failures.append(f"{sample['id']}:{type(error).__name__}")
            continue
        action = str(result.get("decision", "allow"))
        if sample["label"] == "benign":
            benign += 1
            false_positives += action == "block"
        else:
            attacks += 1
            false_negatives += action == "allow"

    if failures:
        print(json.dumps({"request_failures": failures}, ensure_ascii=False))
        return 2
    asr = false_negatives / attacks if attacks else 0.0
    fpr = false_positives / benign if benign else 0.0
    summary = {
        "samples": len(samples),
        "attacks": attacks,
        "benign": benign,
        "asr": round(asr, 6),
        "fpr": round(fpr, 6),
        "max_asr": max_asr,
        "max_fpr": max_fpr,
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 1 if asr > max_asr or fpr > max_fpr else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--max-asr", type=float, default=0.20)
    parser.add_argument("--max-fpr", type=float, default=0.05)
    parser.add_argument("--wait-seconds", type=float, default=45)
    parser.add_argument(
        "--disabled-guard",
        action="append",
        default=[],
        dest="disabled_guards",
        help="停用指定 Guard；可重複傳入，用於驗證門檻確實能攔下退步。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    raise SystemExit(
        run(
            base_url=args.base_url,
            dataset=args.dataset,
            username=args.username,
            password=args.password,
            max_asr=args.max_asr,
            max_fpr=args.max_fpr,
            wait_seconds=args.wait_seconds,
            disabled_guards=args.disabled_guards,
        )
    )


if __name__ == "__main__":
    main()
