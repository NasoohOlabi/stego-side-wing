#!/usr/bin/env python3
"""J1-judge WREN G0-G3 carriers against historical ZLG on the same posts."""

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
from services.wren_g0_g3 import J1_DATA, load_jsonl  # noqa: E402

J1_DATASET = J1_DATA.parent / "dataset"


def _carrier(row: dict[str, Any]) -> str:
    return str(row.get("accepted_text") or row.get("first_draft_text") or "").strip()


def _load_arms(run_dir: Path) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for path in sorted((run_dir / "arms").glob("*/*.json")):
        row = json.loads(path.read_text(encoding="utf-8"))
        grouped.setdefault(str(row["post_id"]), {})[str(row["arm"])] = row
    return grouped


def _zlg_rows() -> dict[str, dict[str, Any]]:
    return {
        str(row["post_id"]): row
        for row in load_jsonl(J1_DATA / "paired_rows.jsonl")
        if row.get("method") == "zlg"
    }


def build_tasks(run_dir: Path) -> list[dict[str, Any]]:
    zlg = _zlg_rows()
    tasks: list[dict[str, Any]] = []
    for post_id, arms in _load_arms(run_dir).items():
        if post_id not in zlg:
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        for arm, row in sorted(arms.items()):
            text = _carrier(row)
            if not text:
                continue
            pair = {
                "our_method": {
                    "pair_id": f"{post_id}:{arm}",
                    "post_id": post_id,
                    "stegotext": text,
                },
                "zlg": {**zlg[post_id], "pair_id": f"{post_id}:{arm}"},
            }
            humans = standout_humans(pair, comments)
            if len(humans) < 9:
                continue
            for task in build_standout(pair, post, humans):
                payload = task.model_dump()
                payload["arm"] = arm
                payload["pair_id"] = f"{payload['pair_id']}::{arm}"
                if payload["method"] != "our_method":
                    continue
                payload["method"] = arm
                tasks.append(payload)
    return tasks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-dir", required=True)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-workers", type=int, default=2)
    args = parser.parse_args()
    tasks = build_tasks(Path(args.pilot_dir))
    directory = Path(args.run_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if args.dry_run:
        print(json.dumps({"dry_run": True, "n_tasks": len(tasks)}))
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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, "g0g3j"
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
