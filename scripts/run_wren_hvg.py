#!/usr/bin/env python3
"""W5 pointwise HVG: freeze a suspicion threshold on held-out humans, apply to screen_48."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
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
    PointwiseTask,
    load_post_comments,
    numbered,
    post_fields,
    task_base,
    task_seed,
)
from services.wren_experiment import (  # noqa: E402
    WREN_PROTOCOL_VERSION,
    completed_task_ids,
    dump_jsonl,
    pending_tasks,
    public_task,
)
from services.wren_g0_g3 import load_jsonl  # noqa: E402
from services.wren_hvg import (  # noqa: E402
    blocked_texts,
    detect,
    extra_human_pool,
    freeze_human_threshold,
    percentile,
    score_from_judgment,
)

J1_ROOT = (
    _REPO_ROOT
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
)
J1_DATA = J1_ROOT / "comparison_dataset"
J1_DATASET = J1_ROOT / "dataset"
HIST_SUSPICION = J1_DATA / "codex_judgments/suspicion_judgments.jsonl"
SPLIT = _REPO_ROOT / "docs/reports/project-wren/wren_split.json"
QUANTILE = 0.95


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _pairs_by_post(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["post_id"]), {})[str(row["method"])] = row
    return grouped


def _split() -> dict[str, Any]:
    return json.loads(SPLIT.read_text(encoding="utf-8"))


def historical_human_by_post(rows: list[dict[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for row in rows:
        if row.get("method") != "human":
            continue
        candidate = str((row.get("prompt_fields") or {}).get("candidate") or "").strip()
        if candidate:
            found[str(row["post_id"])] = " ".join(candidate.split())
    return found


def build_extra_human_tasks(
    *,
    post_ids: list[str],
    humans_per_post: int,
    pairs: dict[str, dict[str, dict[str, Any]]] | None = None,
    historical: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    grouped = pairs or _pairs_by_post(load_jsonl(J1_DATA / "paired_rows.jsonl"))
    hist_humans = historical if historical is not None else historical_human_by_post(load_jsonl(HIST_SUSPICION))
    tasks: list[dict[str, Any]] = []
    for post_id in post_ids:
        pair = grouped.get(post_id)
        if not pair or "our_method" not in pair:
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        row = pair["our_method"]
        pool = extra_human_pool(comments, blocked_texts(pair, hist_humans.get(post_id, "")))
        if len(pool) < humans_per_post:
            continue
        rng = random.Random(task_seed("suspicion", str(row["post_id"]), f"{row['pair_id']}:hvg"))
        picked = rng.sample(pool, k=humans_per_post)
        context = [text for text in comments if text not in picked][:5]
        fields = {**post_fields(post), "numbered_context_comments": numbered(context)}
        for index, human in enumerate(picked, 1):
            mutated = {
                "our_method": {
                    **row,
                    "pair_id": f"{row['pair_id']}::hvg::human{index}",
                    "stegotext": human,
                }
            }
            dumped = PointwiseTask(
                **task_base(
                    "suspicion",
                    mutated,
                    "our_method",
                    {**fields, "candidate": human},
                    {"human": True},
                )
            ).model_dump()
            dumped["method"] = "human"
            dumped["hvg_role"] = f"human{index}"
            dumped["carrier_text"] = human
            tasks.append(dumped)
    return tasks


def collect_scores(
    rows: list[dict[str, Any]], posts: set[str], method: str
) -> list[int]:
    scores: list[int] = []
    for row in rows:
        if str(row.get("post_id")) not in posts or row.get("method") != method:
            continue
        score = score_from_judgment(row)
        if score is not None:
            scores.append(score)
    return scores


def rate_at(scores: list[int], threshold: int) -> dict[str, Any]:
    hits = sum(bool(detect(score, threshold)) for score in scores)
    return {
        "n": len(scores),
        "detected": hits,
        "rate": round(hits / len(scores), 4) if scores else None,
        "mean": round(sum(scores) / len(scores), 2) if scores else None,
    }


def freeze_from_historical() -> dict[str, Any]:
    split = _split()
    held = set(split["held_out_of_244"])
    hist = load_jsonl(HIST_SUSPICION)
    cal = collect_scores(hist, held, "human")
    frozen = freeze_human_threshold(cal, QUANTILE)
    return {
        "protocol": "pointwise-hvg-v1",
        "quantile": QUANTILE,
        "p95": percentile(cal, QUANTILE) if cal else None,
        "threshold": frozen.model_dump(),
        "n_calibration_humans": len(cal),
        "note": (
            "Threshold frozen on held_out_of_244 historical human suspicion scores. "
            "Screen_48 generated texts are not used to choose T."
        ),
    }


def summarize_hvg(*, extra_path: Path | None, out_path: Path) -> dict[str, Any]:
    split = _split()
    screen = set(split["screen_48"])
    held = set(split["held_out_of_244"])
    diagnosis = set(split["diagnosis_pool"])
    hist = load_jsonl(HIST_SUSPICION)
    extra = load_jsonl(extra_path) if extra_path and extra_path.exists() else []
    frozen_meta = freeze_from_historical()
    threshold = int(frozen_meta["threshold"]["threshold"])
    payload = {
        **frozen_meta,
        "calibration_held_out_historical_humans": rate_at(
            collect_scores(hist, held, "human"), threshold
        ),
        "calibration_extra_humans": rate_at(collect_scores(extra, held, "human"), threshold)
        if extra
        else None,
        "screen_48": {
            "human": rate_at(collect_scores(hist, screen, "human"), threshold),
            "our_method": rate_at(collect_scores(hist, screen, "our_method"), threshold),
            "zlg": rate_at(collect_scores(hist, screen, "zlg"), threshold),
        },
        "diagnosis_244": {
            "human": rate_at(collect_scores(hist, diagnosis, "human"), threshold),
            "our_method": rate_at(collect_scores(hist, diagnosis, "our_method"), threshold),
            "zlg": rate_at(collect_scores(hist, diagnosis, "zlg"), threshold),
        },
        "screen_note": (
            "Screen_48 ours/zlg/human rates use the existing 244-post suspicion_v1 file. "
            "Those generated texts were not rejudged. Extra humans are disjoint all-human "
            "controls from held_out_of_244, sampled with seed suspicion:post:pair:hvg."
        ),
    }
    _write_json(out_path, payload)
    return payload


def _judge(directory: Path, tasks: list[dict[str, Any]], args: argparse.Namespace) -> int:
    template_path = _REPO_ROOT / "config/evaluation_prompts/suspicion_v1.txt"
    schema = _REPO_ROOT / "config/evaluation_prompts/schemas/suspicion_v1.schema.json"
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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, "hvg-r0"
    )
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "suspicion_tasks.jsonl").write_text(
        dump_jsonl(public_task(task) for task in tasks), encoding="utf-8"
    )
    (directory / "suspicion_answer_key.jsonl").write_text(
        dump_jsonl({"task_id": task["task_id"], "answer": task["answer"]} for task in tasks),
        encoding="utf-8",
    )
    _write_json(directory / "task_count.json", {"n_tasks": len(tasks), "limit": args.limit})
    if args.dry_run:
        print(json.dumps({"dry_run": True, "n_tasks": len(tasks), "run_dir": str(directory)}))
        return 0
    output = directory / "suspicion_judgments.jsonl"
    done = completed_task_ids(load_jsonl(output) if output.exists() else [])
    pending = pending_tasks(tasks, done)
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
    parser.add_argument("--limit", type=int, default=4, help="Held-out posts for extra-human tasks")
    parser.add_argument("--humans-per-post", type=int, default=2)
    parser.add_argument("--summarize-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-workers", type=int, default=2)
    args = parser.parse_args()
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    frozen = freeze_from_historical()
    _write_json(run_dir / "frozen_threshold.json", frozen)
    extra_path = run_dir / "suspicion_judgments.jsonl"
    if not args.summarize_only:
        held = _split()["held_out_of_244"]
        tasks = build_extra_human_tasks(
            post_ids=held[: args.limit], humans_per_post=args.humans_per_post
        )
        _judge(run_dir, tasks, args)
    summary = summarize_hvg(extra_path=extra_path, out_path=run_dir / "hvg_summary.json")
    print(
        json.dumps(
            {
                "threshold": summary["threshold"],
                "p95": summary.get("p95"),
                "screen_48": summary["screen_48"],
                "extra": summary.get("calibration_extra_humans"),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
