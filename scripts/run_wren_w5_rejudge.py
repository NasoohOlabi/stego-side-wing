#!/usr/bin/env python3
"""W5 canary: rejudge frozen J1 texts on independently sampled paired slates."""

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
    build_standout_variant,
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
from services.wren_g0_g3 import development_post_ids, j1_hit_cells, load_jsonl  # noqa: E402

J1_ROOT = (
    _REPO_ROOT
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
)
J1_DATA = J1_ROOT / "comparison_dataset"
J1_DATASET = J1_ROOT / "dataset"
SLATE_IDS = ("s1", "s2", "s3")


def _pairs_by_post(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["post_id"]), {})[str(row["method"])] = row
    return grouped


def _slate_tasks(
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    comments: list[str],
    *,
    include_original: bool,
) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    if include_original:
        tasks.extend(item.model_dump() for item in build_standout(pair, post, comments))
    for index, slate_id in enumerate(SLATE_IDS):
        tasks.extend(
            item.model_dump()
            for item in build_standout_variant(pair, post, comments, slate_id, slot_shift=index)
        )
    for task in tasks:
        task["pair_id"] = f"{task['pair_id']}::{task['slate_seed']}"
    return tasks


def build_w5_tasks(*, limit: int, include_original: bool) -> list[dict[str, Any]]:
    rows = load_jsonl(J1_DATA / "paired_rows.jsonl")
    grouped = _pairs_by_post(rows)
    selected = development_post_ids(j1_hit_cells(J1_DATA), limit=limit)
    tasks: list[dict[str, Any]] = []
    for post_id in selected:
        pair = grouped.get(post_id)
        if not pair or not {"our_method", "zlg"}.issubset(pair):
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        humans = standout_humans(pair, comments)
        if len(humans) < 9:
            continue
        tasks.extend(_slate_tasks(pair, post, humans, include_original=include_original))
    return tasks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--include-original", action="store_true")
    parser.add_argument("--max-workers", type=int, default=2)
    args = parser.parse_args()
    tasks = build_w5_tasks(limit=args.limit, include_original=bool(args.include_original))
    directory = Path(args.run_dir)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "task_count.json").write_text(
        json.dumps({"n_tasks": len(tasks), "limit": args.limit}) + "\n", encoding="utf-8"
    )
    if args.dry_run:
        _stamp_identities(tasks, args)
        print(json.dumps({"dry_run": True, "n_tasks": len(tasks), "run_dir": str(directory)}))
        return 0
    return _judge(directory, tasks, args)


def _stamp_identities(tasks: list[dict[str, Any]], args: argparse.Namespace) -> None:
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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, "w5r0"
    )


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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, "w5r0"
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


if __name__ == "__main__":
    raise SystemExit(main())
