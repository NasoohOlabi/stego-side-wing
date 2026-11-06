#!/usr/bin/env python3
"""W2: DecodePipeline on feasible edits, then J1 with a shared slate per post."""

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
    build_standout_from_slot,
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
    j1_our_rows,
    load_jsonl,
    post_from_source_row,
    selected_angle_idx,
    source_item,
)
from workflows.pipelines.decode import DecodePipeline  # noqa: E402

J1_ROOT = (
    _REPO_ROOT
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
)
J1_DATA = J1_ROOT / "comparison_dataset"
J1_DATASET = J1_ROOT / "dataset"
EDITS_PATH = _REPO_ROOT / "docs/reports/project-wren/w2_edits.jsonl"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _edits_by_post(path: Path) -> dict[str, dict[str, Any]]:
    rows = load_jsonl(path)
    return {str(row["post_id"]): row for row in rows}


def _pairs_by_post(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["post_id"]), {})[str(row["method"])] = row
    return grouped


def run_decode(*, run_dir: Path, limit: int, edits_path: Path) -> dict[str, Any]:
    pipeline = DecodePipeline()
    our_rows = j1_our_rows()
    edits = _edits_by_post(edits_path)
    post_ids = [post_id for post_id in edits if post_id in our_rows][:limit]
    out_path = run_dir / "decode.jsonl"
    done = {
        (str(row["post_id"]), str(row["treatment"]))
        for row in load_jsonl(out_path)
    }
    rows: list[dict[str, Any]] = load_jsonl(out_path)
    for post_id in post_ids:
        source_row = our_rows[post_id]
        item = source_item(source_row)
        post = post_from_source_row(source_row)
        angles = post.get("angles") if isinstance(post.get("angles"), list) else []
        expected = selected_angle_idx(item)
        for edit in edits[post_id].get("edits") or []:
            treatment = str(edit.get("treatment") or "")
            key = (post_id, treatment)
            if key in done:
                continue
            feasible = bool(edit.get("feasible"))
            text = str(edit.get("text") or "").strip()
            decoded: int | None = None
            error = ""
            if feasible and text and angles:
                try:
                    decoded = pipeline.decode(text, angles)
                except Exception as exc:
                    error = str(exc)
            row = {
                "post_id": post_id,
                "treatment": treatment,
                "feasible": feasible,
                "infeasible_reason": str(edit.get("infeasible_reason") or ""),
                "text": text,
                "word_count": edit.get("word_count"),
                "expected_idx": expected,
                "decoded_idx": decoded,
                "exact": decoded is not None and expected is not None and decoded == expected,
                "error": error,
            }
            rows.append(row)
            done.add(key)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary = _decode_summary(rows)
    _write_json(run_dir / "decode_summary.json", summary)
    return summary


def _decode_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_treatment: dict[str, dict[str, int]] = {}
    for row in rows:
        if not row.get("feasible"):
            continue
        bucket = by_treatment.setdefault(
            str(row["treatment"]), {"n": 0, "exact_n": 0, "decode_none_n": 0}
        )
        bucket["n"] += 1
        bucket["exact_n"] += int(bool(row.get("exact")))
        bucket["decode_none_n"] += int(row.get("decoded_idx") is None)
    rates = {
        key: {**bucket, "exact_rate": bucket["exact_n"] / bucket["n"] if bucket["n"] else None}
        for key, bucket in by_treatment.items()
    }
    return {"n_rows": len(rows), "feasible_by_treatment": rates}


def build_w2_j1_tasks(*, limit: int, edits_path: Path) -> list[dict[str, Any]]:
    grouped = _pairs_by_post(load_jsonl(J1_DATA / "paired_rows.jsonl"))
    edits = _edits_by_post(edits_path)
    post_ids = [post_id for post_id in edits if post_id in grouped][:limit]
    tasks: list[dict[str, Any]] = []
    for post_id in post_ids:
        pair = grouped[post_id]
        if "our_method" not in pair:
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        humans = standout_humans(pair, comments)
        if len(humans) < 9:
            continue
        base = next(item for item in build_standout(pair, post, humans) if item.method == "our_method")
        slot = int(base.answer["inserted_index"]) - 1
        distractors = [row["text"] for row in base.candidates if row["index"] != slot + 1]
        for edit in edits[post_id].get("edits") or []:
            if not edit.get("feasible"):
                continue
            treatment = str(edit.get("treatment") or "")
            mutated = {
                "our_method": {
                    **pair["our_method"],
                    "stegotext": str(edit.get("text") or "").strip(),
                    "pair_id": f"{pair['our_method']['pair_id']}::w2::{treatment}",
                },
                "zlg": pair.get("zlg") or pair["our_method"],
            }
            task = build_standout_from_slot(
                mutated,
                post,
                "our_method",
                distractors,
                slot,
                f"{base.slate_seed}:w2:{treatment}",
            )
            dumped = task.model_dump()
            dumped["pair_id"] = mutated["our_method"]["pair_id"]
            dumped["w2_treatment"] = treatment
            tasks.append(dumped)
    return tasks


def run_j1(*, run_dir: Path, limit: int, edits_path: Path, args: argparse.Namespace) -> int:
    tasks = build_w2_j1_tasks(limit=limit, edits_path=edits_path)
    directory = run_dir / "j1"
    directory.mkdir(parents=True, exist_ok=True)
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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, "w2j1"
    )
    (directory / "standout_tasks.jsonl").write_text(
        dump_jsonl(public_task(task) for task in tasks), encoding="utf-8"
    )
    (directory / "task_count.json").write_text(
        json.dumps({"n_tasks": len(tasks), "limit": limit}) + "\n", encoding="utf-8"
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
    parser.add_argument("--edits", default=str(EDITS_PATH))
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--decode-only", action="store_true")
    parser.add_argument("--j1-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-workers", type=int, default=2)
    args = parser.parse_args()
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    edits_path = Path(args.edits)
    if not args.j1_only:
        summary = run_decode(run_dir=run_dir, limit=args.limit, edits_path=edits_path)
        print(json.dumps({"decode": summary}, default=str))
    if args.decode_only:
        return 0
    return run_j1(run_dir=run_dir, limit=args.limit, edits_path=edits_path, args=args)


if __name__ == "__main__":
    raise SystemExit(main())
