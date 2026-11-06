#!/usr/bin/env python3
"""W5 sensitivity protocols: parent-aware slates, unconstrained prompt, second judge."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Literal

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
    build_standout_parent_aware,
    comment_ancestry,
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
from services.wren_g0_g3 import (  # noqa: E402
    development_post_ids,
    insert_parent_body,
    j1_hit_cells,
    load_jsonl,
    source_item,
)

J1_ROOT = (
    _REPO_ROOT
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
)
J1_DATA = J1_ROOT / "comparison_dataset"
J1_DATASET = J1_ROOT / "dataset"
Protocol = Literal["parent_aware", "unconstrained", "original"]
TEMPLATES = {
    "parent_aware": "standout_parent_aware_v1.txt",
    "unconstrained": "standout_unconstrained_v1.txt",
    "original": "standout_v1.txt",
}


def _pairs_by_post(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["post_id"]), {})[str(row["method"])] = row
    return grouped


def _insert_parents(pair: dict[str, dict[str, Any]], post: dict[str, Any]) -> dict[str, str]:
    parents: dict[str, str] = {}
    fallback = f"[original post] {post.get('title') or 'original post'}"
    for method in ("our_method", "zlg"):
        row = pair.get(method)
        if not row:
            continue
        try:
            body = insert_parent_body(source_item(row), post)
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            body = ""
        parents[method] = body or fallback
    return parents


def build_protocol_tasks(*, protocol: Protocol, limit: int) -> list[dict[str, Any]]:
    rows = load_jsonl(J1_DATA / "paired_rows.jsonl")
    grouped = _pairs_by_post(rows)
    selected = development_post_ids(j1_hit_cells(J1_DATA), limit=limit)
    tasks: list[dict[str, Any]] = []
    skipped: list[str] = []
    for post_id in selected:
        pair = grouped.get(post_id)
        if not pair or not {"our_method", "zlg"}.issubset(pair):
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        if protocol == "parent_aware":
            ancestry = comment_ancestry(post)
            humans = _standout_human_ancestry_count(pair, ancestry)
            if humans < 9:
                skipped.append(post_id)
                continue
            built = build_standout_parent_aware(pair, post, ancestry, _insert_parents(pair, post))
        else:
            humans = standout_humans(pair, comments)
            if len(humans) < 9:
                skipped.append(post_id)
                continue
            built = build_standout(pair, post, humans)
        dumped = [item.model_dump() for item in built]
        for task in dumped:
            task["pair_id"] = f"{task['pair_id']}::{protocol}::{task['slate_seed']}"
        tasks.extend(dumped)
    return tasks


def _standout_human_ancestry_count(
    pair: dict[str, dict[str, Any]], ancestry: list[tuple[str, str]]
) -> int:
    blocked = {
        " ".join(str(pair[method].get("stegotext") or "").split())
        for method in ("our_method", "zlg")
    }
    return sum(1 for text, parent in ancestry if text not in blocked and parent.strip())


def _stamp_and_judge(directory: Path, tasks: list[dict[str, Any]], args: argparse.Namespace) -> int:
    template_path = _REPO_ROOT / "config/evaluation_prompts" / TEMPLATES[args.protocol]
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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, args.repeat_id
    )
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "standout_tasks.jsonl").write_text(
        dump_jsonl(public_task(task) for task in tasks), encoding="utf-8"
    )
    (directory / "task_count.json").write_text(
        json.dumps(
            {
                "n_tasks": len(tasks),
                "limit": args.limit,
                "protocol": args.protocol,
                "backend": args.backend,
                "model": model,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    if args.dry_run:
        print(json.dumps({"dry_run": True, "n_tasks": len(tasks), "run_dir": str(directory)}))
        return 0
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument(
        "--protocol", choices=("parent_aware", "unconstrained", "original"), required=True
    )
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--max-workers", type=int, default=2)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--repeat-id", default="")
    args = parser.parse_args()
    if not args.repeat_id:
        args.repeat_id = f"{args.protocol}-{args.backend}"
    tasks = build_protocol_tasks(protocol=args.protocol, limit=args.limit)
    return _stamp_and_judge(Path(args.run_dir), tasks, args)


if __name__ == "__main__":
    raise SystemExit(main())
