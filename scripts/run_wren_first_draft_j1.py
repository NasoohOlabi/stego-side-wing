#!/usr/bin/env python3
"""J1 on first drafts that differ from accepted carriers. Decode already ran."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import run_codex_judge as judge_runner  # noqa: E402

from services.codex_judge_client import CodexJudgeConfig, default_model_for_backend  # noqa: E402
from services.judge_slate_service import (  # noqa: E402
    build_standout,
    load_post_comments,
    standout_humans,
)
from services.wren_experiment import (  # noqa: E402
    WREN_PROTOCOL_VERSION,
    completed_task_ids,
    dump_jsonl,
    pending_tasks,
    public_task,
)
from services.wren_g0_g3 import load_jsonl  # noqa: E402

J1_ROOT = (
    _REPO_ROOT
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
)
J1_DATA = J1_ROOT / "comparison_dataset"
J1_DATASET = J1_ROOT / "dataset"
DECODE_PATH = (
    _REPO_ROOT / "metrics/experiments/wren/w4/first_draft_decode_20260919/first_draft_decode.jsonl"
)
ARM_ROOTS = {
    "G1": _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms",
    "G3": _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms",
    "G5": _REPO_ROOT / "metrics/experiments/wren/g4_g5_barb/g4_g5_barb_screen48_20260919/arms",
    "BARB": _REPO_ROOT / "metrics/experiments/wren/g4_g5_barb/g4_g5_barb_screen48_20260919/arms",
}


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _pairs_by_post(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["post_id"]), {})[str(row["method"])] = row
    return grouped


def differing_rows(path: Path = DECODE_PATH) -> list[dict[str, Any]]:
    return [row for row in load_jsonl(path) if row.get("text_differs") and row.get("arm") in ARM_ROOTS]


def _arm_text(post_id: str, arm: str) -> str:
    path = ARM_ROOTS[arm] / post_id / f"{arm}.json"
    row = json.loads(path.read_text(encoding="utf-8"))
    return str(row.get("first_draft_text") or "").strip()


def build_first_draft_j1_tasks(*, limit_posts: int) -> list[dict[str, Any]]:
    grouped = _pairs_by_post(load_jsonl(J1_DATA / "paired_rows.jsonl"))
    rows = differing_rows()
    post_ids: list[str] = []
    for row in rows:
        post_id = str(row["post_id"])
        if post_id not in post_ids:
            post_ids.append(post_id)
    if limit_posts > 0:
        post_ids = post_ids[:limit_posts]
    allowed = set(post_ids)
    tasks: list[dict[str, Any]] = []
    for row in rows:
        post_id = str(row["post_id"])
        if post_id not in allowed:
            continue
        pair = grouped.get(post_id)
        if not pair or "our_method" not in pair:
            continue
        arm = str(row["arm"])
        text = _arm_text(post_id, arm)
        if not text:
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        fake = {
            "our_method": {
                **pair["our_method"],
                "stegotext": text,
                "pair_id": f"{pair['our_method']['pair_id']}::first_draft::{arm}",
            },
            "zlg": pair.get("zlg") or pair["our_method"],
        }
        if len(standout_humans(fake, comments)) < 9:
            continue
        task = build_standout(fake, post, comments)[0].model_dump()
        task["arm"] = arm
        task["pair_id"] = fake["our_method"]["pair_id"]
        task["first_draft_exact"] = row.get("first_draft_exact")
        task["accepted_exact"] = row.get("accepted_exact")
        tasks.append(task)
    return tasks


def summarize(judgments: list[dict[str, Any]]) -> dict[str, Any]:
    by_arm: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "hit": 0, "errors": 0, "ok": 0})
    for row in judgments:
        arm = str(row.get("arm") or "?")
        bucket = by_arm[arm]
        bucket["n"] += 1
        if row.get("error"):
            bucket["errors"] += 1
            continue
        bucket["ok"] += 1
        inserted = int(row["answer"]["inserted_index"])
        bucket["hit"] += int(row.get("result", {}).get("inserted_index") == inserted)
    out = {}
    for arm, bucket in sorted(by_arm.items()):
        ok = bucket["ok"]
        out[arm] = {
            **bucket,
            "rate": round(bucket["hit"] / ok, 4) if ok else None,
        }
    return {"n_rows": len(judgments), "by_arm": out}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit-posts", type=int, default=0)
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-workers", type=int, default=2)
    args = parser.parse_args()
    tasks = build_first_draft_j1_tasks(limit_posts=args.limit_posts)
    directory = Path(args.run_dir)
    directory.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for task in tasks:
        counts[str(task.get("arm"))] = counts.get(str(task.get("arm")), 0) + 1
    _write_json(directory / "task_count.json", {"n_tasks": len(tasks), "by_arm": counts})
    if args.dry_run:
        print(json.dumps({"dry_run": True, "n_tasks": len(tasks), "by_arm": counts}))
        return 0
    template_path = _REPO_ROOT / "config/evaluation_prompts/standout_v1.txt"
    schema = _REPO_ROOT / "config/evaluation_prompts/schemas/standout_v1.schema.json"
    template = template_path.read_text(encoding="utf-8")
    prompt_hash = hashlib.sha256(template_path.read_bytes()).hexdigest()
    schema_hash = hashlib.sha256(schema.read_bytes()).hexdigest()
    model = args.model or default_model_for_backend(args.backend)
    config = CodexJudgeConfig(
        backend=args.backend,
        model=model,
        reasoning_effort="high",
        ignore_user_config=args.backend == "codex",
    )
    judge_runner.prepare_tasks(
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, "fdj1-r0"
    )
    (directory / "standout_tasks.jsonl").write_text(
        dump_jsonl(public_task(task) for task in tasks), encoding="utf-8"
    )
    output = directory / "standout_judgments.jsonl"
    done = completed_task_ids(load_jsonl(output) if output.exists() else [])
    pending = pending_tasks(tasks, done)
    from concurrent.futures import ThreadPoolExecutor, as_completed

    with ThreadPoolExecutor(max_workers=args.max_workers) as pool:
        futures = [
            pool.submit(judge_runner.run_judge_task, task, template, schema, prompt_hash, schema_hash, config)
            for task in pending
        ]
        with output.open("a", encoding="utf-8") as stream:
            for future in as_completed(futures):
                row = future.result()
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
    summary = summarize(load_jsonl(output))
    _write_json(directory / "j1_summary.json", summary)
    print(json.dumps({"pending": len(pending), **summary}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
