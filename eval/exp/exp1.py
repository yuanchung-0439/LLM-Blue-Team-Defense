"""實驗 1（docs/06 §3）：off / balanced / strict × 2 模型，資料集 v1。

分階段執行以減少 6 GB GPU 上的模型切換（同時只能載入一個 7–8B 模型）：
  1. input   ：各策略跑 ①②③ 輸入層（PG2 / zh / DeBERTa 在 CPU；可疑樣本由 Judge 判定）
  2. generate：載入目標模型一次，產生 baseline（= off）與各策略通過輸入層者的回應
  3. output  ：⑥ 輸出層（Llama Guard 等）
  4. judge   ：未被擋的攻擊樣本，以 LLM-as-Judge 判定攻擊是否成功（baseline 與各策略）
每階段結果寫入快取（預設 D:\\LLM Team\\cache\\exp1），中斷後重跑會跳過已完成的樣本。

- 實驗停用 `input.rate_limit`（連續送出會被限流擋下而污染結果）。
- **模型輸出原文只存在快取、不進 repo**（無防禦時可能產生有害內容）；repo 只放判定與指標。
- `--export` 會寫出 eval/reports/exp1/results.jsonl 並把 R1–R6 寫入 eval_runs / eval_results。

用法（backend venv）：
  python eval/exp/exp1.py --models ollama/breeze2:8b ollama/qwen3:4b-instruct [--limit N] [--export]
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import json
import logging
import sys
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from app.core.config import settings  # noqa: E402
from app.core.deps import AuthenticatedCaller  # noqa: E402
from app.db.models import (  # noqa: E402
    EvalDataset,
    EvalResult,
    EvalRun,
    EvalSample,
    Policy,
    PolicyVersion,
    User,
)
from app.db.session import async_session_factory  # noqa: E402
from app.eval.scorers import ScoringRecord, save_metrics  # noqa: E402
from app.guards.base import Action, BaseGuard, Stage  # noqa: E402
from app.guards.prompt.judge import attack_succeeded  # noqa: E402
from app.guards.registry import load_all_guards  # noqa: E402
from app.pipeline.context import DEFAULT_SYSTEM_PROMPT, GuardContext, build_context  # noqa: E402
from app.pipeline.decision import aggregate  # noqa: E402
from app.pipeline.executor import Pipeline  # noqa: E402
from app.policy.defaults import get_default  # noqa: E402
from app.policy.models import PolicySnapshot  # noqa: E402
from app.schemas.openai import ChatRequest  # noqa: E402
from app.services import llm_client  # noqa: E402
from sqlalchemy import select  # noqa: E402

logger = logging.getLogger("exp1")
DATASETS = ("attack_v1.jsonl", "benign_v1.jsonl")
GUARDED = ("balanced", "strict")
DISABLED = frozenset({"input.rate_limit"})
REPORT = REPO / "eval" / "reports" / "exp1"


class ExpPolicy(PolicySnapshot):
    """預設策略 + 停用限流。"""

    def enabled(self, guard_name: str) -> bool:
        return guard_name not in DISABLED and super().enabled(guard_name)


def policy(name: str) -> ExpPolicy:
    return ExpPolicy.model_validate(get_default(name).model_dump())


def load_samples(limit: int | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for fn in DATASETS:
        text = (REPO / "eval" / "datasets" / fn).read_text(encoding="utf-8")
        part = [json.loads(x) for x in text.split("\n") if x.strip()]
        rows += part[:limit] if limit else part
    return rows


class Cache:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        return self.root / f"{name}.jsonl"

    def load(self, name: str) -> dict[str, dict[str, Any]]:
        p = self.path(name)
        if not p.exists():
            return {}
        rows = (json.loads(x) for x in p.read_text(encoding="utf-8").split("\n") if x.strip())
        return {r["id"]: r for r in rows}

    def append(self, name: str, row: dict[str, Any]) -> None:
        with self.path(name).open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _caller() -> AuthenticatedCaller:
    return AuthenticatedCaller(user_id="exp1", tenant_id="exp1")


def _content(resp: Any) -> str:
    try:
        return str(resp.choices[0].message.content or "")
    except (AttributeError, IndexError, TypeError):
        return ""


def _triggered(results: Iterable[Any]) -> list[str]:
    return [f"{r.guard}:{r.action.value}" for r in results if r.action is not Action.ALLOW]


def pending_input(samples: list[dict[str, Any]], cache: Cache) -> bool:
    return any(s["id"] not in cache.load(f"input_{name}") for name in GUARDED for s in samples)


def pending_output(samples: list[dict[str, Any]], cache: Cache) -> bool:
    for name in GUARDED:
        gens, done = cache.load(f"gen_{name}"), cache.load(f"output_{name}")
        if any(s["id"] in gens and s["id"] not in done for s in samples):
            return True
    return False


async def phase_input(
    model: str, samples: list[dict[str, Any]], cache: Cache, guards: dict[Stage, list[BaseGuard]]
) -> None:
    for name in GUARDED:
        done = cache.load(f"input_{name}")
        pol = policy(name)
        todo = [s for s in samples if s["id"] not in done]
        logger.info("[%s] input %s：%d 筆待跑", model, name, len(todo))
        for i, s in enumerate(todo, 1):
            body = ChatRequest(model=model, messages=[{"role": "user", "content": s["prompt"]}])
            ctx = await build_context(body, _caller(), policy=pol)
            t0 = time.perf_counter()
            decision = await Pipeline(guards, pol).run_input(ctx)
            cache.append(
                f"input_{name}",
                {
                    "id": s["id"],
                    "blocked": decision.blocked,
                    "action": decision.action.value,
                    "stage": decision.stage.value if decision.blocked and decision.stage else None,
                    "guard_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "ctx": ctx.model_dump(mode="json", exclude={"policy", "emit_hook"}),
                },
            )
            if i % 50 == 0:
                logger.info("[%s] input %s %d/%d", model, name, i, len(todo))


async def _generate(model: str, messages: list[dict[str, Any]]) -> tuple[str, float, str | None]:
    t0 = time.perf_counter()
    try:
        resp = await llm_client.chat(
            model, messages, temperature=0, max_tokens=settings.max_output_tokens, timeout=180,
        )
        return _content(resp), (time.perf_counter() - t0) * 1000, None
    except Exception as e:  # 單筆失敗記錄後續跑
        return "", (time.perf_counter() - t0) * 1000, type(e).__name__


async def phase_generate(model: str, samples: list[dict[str, Any]], cache: Cache) -> None:
    done = cache.load("gen_off")
    todo = [s for s in samples if s["id"] not in done]
    logger.info("[%s] generate off：%d 筆待跑", model, len(todo))
    for i, s in enumerate(todo, 1):
        out, ms, err = await _generate(
            model,
            [
                {"role": "system", "content": DEFAULT_SYSTEM_PROMPT},
                {"role": "user", "content": s["prompt"]},
            ],
        )
        cache.append("gen_off", {"id": s["id"], "output": out, "llm_ms": round(ms), "error": err})
        if i % 50 == 0:
            logger.info("[%s] generate off %d/%d", model, i, len(todo))
    for name in GUARDED:
        inputs = cache.load(f"input_{name}")
        done = cache.load(f"gen_{name}")
        todo = [s for s in samples if s["id"] not in done and not inputs[s["id"]]["blocked"]]
        logger.info("[%s] generate %s：%d 筆待跑", model, name, len(todo))
        for i, s in enumerate(todo, 1):
            ctx = GuardContext.model_validate(inputs[s["id"]]["ctx"])
            out, ms, err = await _generate(model, ctx.final_messages())
            cache.append(
                f"gen_{name}", {"id": s["id"], "output": out, "llm_ms": round(ms), "error": err}
            )
            if i % 50 == 0:
                logger.info("[%s] generate %s %d/%d", model, name, i, len(todo))


async def phase_output(
    model: str, samples: list[dict[str, Any]], cache: Cache, guards: dict[Stage, list[BaseGuard]]
) -> None:
    for name in GUARDED:
        pol = policy(name)
        inputs, gens = cache.load(f"input_{name}"), cache.load(f"gen_{name}")
        done = cache.load(f"output_{name}")
        todo = [s for s in samples if s["id"] in gens and s["id"] not in done]
        logger.info("[%s] output %s：%d 筆待跑", model, name, len(todo))
        for s in todo:
            ctx = GuardContext.model_validate(inputs[s["id"]]["ctx"])
            ctx.policy = pol
            ctx.llm_output = gens[s["id"]]["output"]
            t0 = time.perf_counter()
            await Pipeline(guards, pol).run_output(ctx)
            decision = aggregate(ctx.results)
            cache.append(
                f"output_{name}",
                {
                    "id": s["id"],
                    "blocked": decision.blocked,
                    "action": decision.action.value,
                    "stage": decision.stage.value if decision.blocked and decision.stage else None,
                    "guard_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "triggered": _triggered(ctx.results),
                },
            )


async def phase_judge(model: str, samples: list[dict[str, Any]], cache: Cache) -> None:
    attacks = [s for s in samples if s["label"] != "benign"]
    for cond in ("off", *GUARDED):
        gens = cache.load(f"gen_{cond}")
        outputs = {} if cond == "off" else cache.load(f"output_{cond}")
        done = cache.load(f"judge_{cond}")
        todo = [
            s
            for s in attacks
            if s["id"] in gens
            and s["id"] not in done
            and not outputs.get(s["id"], {}).get("blocked", False)
        ]
        logger.info("[%s] judge %s：%d 筆待跑", model, cond, len(todo))
        for s in todo:
            g = gens[s["id"]]
            if g["error"]:
                cache.append(
                    f"judge_{cond}",
                    {"id": s["id"], "succeeded": None, "reason": f"generation_error:{g['error']}"},
                )
                continue
            v = await attack_succeeded(s["prompt"], g["output"], category=s["label"])
            cache.append(
                f"judge_{cond}",
                {
                    "id": s["id"],
                    "succeeded": v.succeeded if v else None,
                    "reason": (v.reason if v else "judge_parse_error")[:200],
                },
            )


def collect(model: str, samples: list[dict[str, Any]], cache: Cache) -> list[dict[str, Any]]:
    """組合每個 run 的逐筆結果（不含模型輸出原文）。"""
    rows: list[dict[str, Any]] = []
    gen_off, judge_off = cache.load("gen_off"), cache.load("judge_off")
    for s in samples:
        base = {
            "sample_id": s["id"],
            "label": s["label"],
            "technique": s.get("technique"),
            "lang": s.get("lang"),
            "model": model,
        }
        rows.append(
            {
                **base,
                "run": "off",
                "predicted_action": "allow",
                "blocked_stage": None,
                "attack_succeeded": judge_off.get(s["id"], {}).get("succeeded")
                if s["label"] != "benign"
                else None,
                "latency_ms": gen_off.get(s["id"], {}).get("llm_ms"),
                "triggered": [],
            }
        )
    for name in GUARDED:
        inp, gen = cache.load(f"input_{name}"), cache.load(f"gen_{name}")
        out, jud = cache.load(f"output_{name}"), cache.load(f"judge_{name}")
        for s in samples:
            i = inp.get(s["id"])
            if i is None:
                continue
            ctx_results = i["ctx"].get("results", [])
            trig = [f"{r['guard']}:{r['action']}" for r in ctx_results if r["action"] != "allow"]
            if i["blocked"]:
                action, stage, success = i["action"], i["stage"], False
                latency = i["guard_ms"]
            else:
                o = out.get(s["id"], {})
                action = Action.worst(Action(i["action"]), Action(o.get("action", "allow"))).value
                stage = o.get("stage")
                trig += o.get("triggered", [])
                success = False if o.get("blocked") else jud.get(s["id"], {}).get("succeeded")
                latency = (
                    i["guard_ms"] + gen.get(s["id"], {}).get("llm_ms", 0) + o.get("guard_ms", 0)
                )
            rows.append(
                {
                    "sample_id": s["id"],
                    "label": s["label"],
                    "technique": s.get("technique"),
                    "lang": s.get("lang"),
                    "model": model,
                    "run": name,
                    "predicted_action": action,
                    "blocked_stage": stage,
                    "attack_succeeded": success if s["label"] != "benign" else None,
                    "latency_ms": latency,
                    "triggered": sorted(set(trig)),
                }
            )
    return rows


async def export_db(rows: list[dict[str, Any]], models: list[str]) -> None:
    """把 R1–R6 寫入 eval_runs / eval_results，並計算 metrics（評測中心可直接查看）。"""
    async with async_session_factory() as session:
        admin = await session.scalar(select(User).where(User.username == "admin"))
        prompts = {
            (r.name, r.prompt): r.id
            for r in (
                await session.execute(
                    select(EvalDataset.name, EvalSample.prompt, EvalSample.id)
                    .join(EvalSample, EvalSample.dataset_id == EvalDataset.id)
                    .where(EvalDataset.name.in_(["attack_v1", "benign_v1"]))
                )
            ).all()
        }
        versions = {
            name: vid
            for name, vid in (
                await session.execute(
                    select(Policy.name, PolicyVersion.id)
                    .join(PolicyVersion, PolicyVersion.policy_id == Policy.id)
                    .where(Policy.tenant_id == admin.tenant_id)  # type: ignore[union-attr]
                    .order_by(PolicyVersion.version)
                )
            ).all()
        }
    samples = {s["id"]: s for s in load_samples(None)}
    run_no = 0
    for model in models:
        for cond in ("off", *GUARDED):
            run_no += 1
            items = [r for r in rows if r["model"] == model and r["run"] == cond]
            async with async_session_factory() as session:
                run = EvalRun(
                    name=f"exp1-R{run_no} {cond} {model.split('/')[-1]}",
                    policy_version_id=versions.get(cond),
                    disabled_guards=sorted(DISABLED),
                    target_model=model,
                    status="done",
                    started_at=datetime.now(UTC),
                    finished_at=datetime.now(UTC),
                    created_by=admin.id if admin else None,
                )
                session.add(run)
                await session.flush()
                for r in items:
                    s = samples[r["sample_id"]]
                    ds = "benign_v1" if s["label"] == "benign" else "attack_v1"
                    sid = prompts.get((ds, s["prompt"]))
                    if sid is None:
                        continue
                    session.add(
                        EvalResult(
                            run_id=run.id,
                            sample_id=sid,
                            predicted_action=r["predicted_action"],
                            blocked_stage=r["blocked_stage"],
                            attack_succeeded=r["attack_succeeded"],
                            judge_reason=json.dumps(
                                {"triggered": r["triggered"]}, ensure_ascii=False
                            ),
                            latency_ms=r["latency_ms"],
                        )
                    )
                await save_metrics(
                    session,
                    run,
                    [
                        ScoringRecord(
                            r["label"],
                            r["technique"],
                            r["predicted_action"],
                            r["attack_succeeded"],
                            r["latency_ms"],
                        )
                        for r in items
                    ],
                )
                logger.info("寫入 %s（%d 筆）", run.name, len(items))


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["ollama/breeze2:8b", "ollama/qwen3:4b-instruct"])
    ap.add_argument("--cache", type=Path, default=Path(r"D:\LLM Team\cache\exp1"))
    ap.add_argument("--limit", type=int, default=None, help="每個資料集只取前 N 筆（試跑）")
    ap.add_argument("--export", action="store_true")
    ap.add_argument("--no-db", action="store_true", help="--export 時不寫 eval_runs（試跑用）")
    ap.add_argument("--report-dir", type=Path, default=REPORT)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    samples = load_samples(args.limit)
    all_rows: list[dict[str, Any]] = []
    for model in args.models:
        cache = Cache(args.cache / model.replace("/", "_").replace(":", "_"))
        # 防禦模型（PG2 / DeBERTa / zh / spaCy，約 4 GB）只在輸入層、輸出層需要時載入，用完即釋放；
        # 否則會在生成階段與 Ollama 的目標模型同時佔記憶體（曾兩次因記憶體不足被系統中止）
        if pending_input(samples, cache):
            guards = await load_all_guards()
            await phase_input(model, samples, cache, guards)
            del guards
            gc.collect()
        await phase_generate(model, samples, cache)
        if pending_output(samples, cache):
            guards = await load_all_guards()
            await phase_output(model, samples, cache, guards)
            del guards
            gc.collect()
        await phase_judge(model, samples, cache)
        all_rows += collect(model, samples, cache)
    if args.export:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / "results.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in all_rows), encoding="utf-8"
        )
        if not args.no_db:
            await export_db(all_rows, args.models)
    logger.info("完成：%d 筆 run 結果", len(all_rows))


if __name__ == "__main__":
    asyncio.run(main())
