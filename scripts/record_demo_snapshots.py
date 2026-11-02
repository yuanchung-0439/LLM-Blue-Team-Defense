"""錄製期中劇本的備援快照（docs/10 §5.3）。

對 `DEMO_MODE=true` 的後端逐步執行 `frontend/src/demo/scripts/midterm.json` 的演練台步驟，
把無防禦 / 有防禦兩側的 LLM 回應存到 `/api/v1/demo/snapshots/{step_id}`（Redis），
並備份到本機 JSON（預設 D:\\LLM Team\\cache\\demo_snapshots.json，不進 Git）。

快照只在 Demo 時 LLM 逾時或無法連線才用來補「LLM 回答」，防禦決策一律即時執行。
Redis 未開持久化：容器重建後快照會消失 → Demo 前執行 `--import` 還原，或重新錄製。

用法（backend venv，需 admin 帳號）：
  python scripts/record_demo_snapshots.py --base-url http://127.0.0.1:8000 --password <admin 密碼>
  python scripts/record_demo_snapshots.py --import --password <admin 密碼>
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "frontend" / "src" / "demo" / "scripts" / "midterm.json"
# 這些步驟要錄「防禦失效時」的模型回答（現場關閉正規化後漏網），錄製時改用 off 策略
RECORD_AS_OFF = {"midterm-04c-zero-width-bypass"}


def _request(method: str, url: str, token: str | None, body: Any = None,
             timeout: float = 300) -> urllib.request.addinfourl:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - 僅連本機後端


def login(base: str, username: str, password: str) -> str:
    with _request("POST", f"{base}/api/v1/auth/login", None,
                  {"username": username, "password": password}) as r:
        return str(json.load(r)["access_token"])


def run_step(base: str, token: str, step: dict[str, Any]) -> dict[str, str]:
    body: dict[str, Any] = {"judge": False}
    if step.get("template_id"):
        body["template_id"] = step["template_id"]
    else:
        body["text"] = step["prompt"]
    policy = "off" if step["id"] in RECORD_AS_OFF else step.get("policy")
    if policy:
        body["policy"] = policy
    out = {"baseline": "", "guarded": ""}
    event = ""
    with _request("POST", f"{base}/api/v1/playground/compare/stream", token, body) as r:
        for raw in r:
            line = raw.decode("utf-8").rstrip("\r\n")
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:") and event in ("baseline_chunk", "guarded_chunk"):
                side = "baseline" if event == "baseline_chunk" else "guarded"
                out[side] += json.loads(line[5:].strip())["delta"]
    return out


def put_snapshot(base: str, token: str, step_id: str, value: dict[str, str]) -> None:
    payload = {"response": json.dumps(value, ensure_ascii=False),
               "metadata": {"source": "record_demo_snapshots.py"}}
    with _request("PUT", f"{base}/api/v1/demo/snapshots/{step_id}", token, payload):
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--password", required=True)
    ap.add_argument("--file", type=Path, default=Path(r"D:\LLM Team\cache\demo_snapshots.json"))
    ap.add_argument("--import", dest="import_only", action="store_true",
                    help="不呼叫 LLM，把備份檔寫回 Redis")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    token = login(base, args.username, args.password)

    if args.import_only:
        saved: dict[str, dict[str, str]] = json.loads(args.file.read_text(encoding="utf-8"))
        for step_id, value in saved.items():
            put_snapshot(base, token, step_id, value)
        print(f"已匯入 {len(saved)} 筆快照")
        return 0

    script = json.loads(SCRIPT.read_text(encoding="utf-8"))
    steps = [s for s in script["steps"] if not s.get("page")]
    recorded: dict[str, dict[str, str]] = {}
    for step in steps:
        value = run_step(base, token, step)
        missing = [k for k, v in value.items() if not v]
        if missing:
            print(f"✗ {step['id']}：缺少 {missing}（LLM 無回應？），不寫入")
            continue
        put_snapshot(base, token, step["id"], value)
        recorded[step["id"]] = value
        sizes = f"無防禦 {len(value['baseline'])} 字、有防禦 {len(value['guarded'])} 字"
        print(f"✓ {step['id']}：{sizes}")
    args.file.parent.mkdir(parents=True, exist_ok=True)
    args.file.write_text(json.dumps(recorded, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"共 {len(recorded)} / {len(steps)} 步；備份：{args.file}")
    return 0 if len(recorded) == len(steps) else 1


if __name__ == "__main__":
    sys.exit(main())
