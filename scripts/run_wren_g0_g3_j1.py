#!/usr/bin/env python3
"""J1 standout on successful G0-G3 carriers. Independent of the frozen ZLG pair."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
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
DEFAULT_ARMS = _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms"


def _pairs_by_post(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["post_id"]), {})[str(row["method"])] = row
    return grouped


def _carrier_text(row: dict[str, Any]) -> str:
    if str(row.get("outcome") or "") != "successful_carrier":
        return ""
    return str(row.get("accepted_text") or row.get("first_draft_text") or "").strip()


def build_g0_g3_j1_tasks(*, arms_dir: Path, limit_posts: int) -> list[dict[str, Any]]:
    grouped = _pairs_by_post(load_jsonl(J1_DATA / "paired_rows.jsonl"))
    post_dirs = sorted(path for path in arms_dir.iterdir() if path.is_dir())
    if limit_posts > 0:
        post_dirs = post_dirs[:limit_posts]
    tasks: list[dict[str, Any]] = []
    for post_dir in post_dirs:
        post_id = post_dir.name
        pair = grouped.get(post_id)
        if not pair or not {"our_method", "zlg"}.issubset(pair):
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        for arm_path in sorted(post_dir.glob("G*.json")) + sorted(post_dir.glob("BARB.json")):
            row = json.loads(arm_path.read_text(encoding="utf-8"))
            text = _carrier_text(row)
            if not text:
                continue
            arm = str(row["arm"])
            fake = {
                "our_method": {
                    **pair["our_method"],
                    "stegotext": text,
                    "pair_id": f"{pair['our_method']['pair_id']}::{arm}",
                },
                "zlg": {
                    **pair["zlg"],
                    "pair_id": f"{pair['zlg']['pair_id']}::{arm}",
                },
            }
            if len(standout_humans(fake, comments)) < 9:
                continue
            ours = build_standout(fake, post, comments)[0].model_dump()
            ours["arm"] = arm
            ours["prompt_style"] = row.get("prompt_style")
            ours["pair_id"] = f"{ours['pair_id']}::{ours['slate_seed']}"
            tasks.append(ours)
    return tasks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arms-dir", type=Path, default=DEFAULT_ARMS)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit-posts", type=int, default=0)
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-workers", type=int, default=1)
    args = parser.parse_args()
    tasks = build_g0_g3_j1_tasks(arms_dir=args.arms_dir, limit_posts=args.limit_posts)
    directory = Path(args.run_dir)
    directory.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for task in tasks:
        counts[str(task.get("arm"))] = counts.get(str(task.get("arm")), 0) + 1
    (directory / "task_count.json").write_text(
        json.dumps({"n_tasks": len(tasks), "by_arm": counts, "limit_posts": args.limit_posts}) + "\n",
        encoding="utf-8",
    )
    if args.dry_run:
        print(json.dumps({"dry_run": True, "n_tasks": len(tasks), "by_arm": counts}))
        return 0
    return _judge(directory, tasks, args)


def _judge(directory: Path, tasks: list[dict[str, Any]], args: argparse.Namespace) -> int:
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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, "g0g3j1r0"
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
    print(json.dumps({"n_tasks": len(tasks), "pending": len(pending), "run_dir": str(directory)}))
    return 0


# Public experiment interfaces; retain legacy helper names for compatibility.
pairs_by_post = _pairs_by_post


if __name__ == "__main__":
    raise SystemExit(main())
