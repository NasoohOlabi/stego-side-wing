#!/usr/bin/env python3
"""W4 J1: first-draft vs accepted on traced G0-G3 20260920 (not live 20260919)."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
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
    load_post_comments,
    slate_seed_key,
    standout_humans,
    standout_pair_tasks,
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
    j1_hit_cells,
    j1_our_rows,
    load_jsonl,
)

J1_ROOT = (
    _REPO_ROOT
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
)
J1_DATA = J1_ROOT / "comparison_dataset"
J1_DATASET = J1_ROOT / "dataset"
TRACED_ARMS = _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_traced_screen48_20260920/arms"
PAYLOAD_ARMS = ("G1", "G3")
REPEAT_ID = "w4fdacc-traced-r0"
CAMPAIGN = "traced20260920"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _pairs_by_post(rows: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["post_id"]), {})[str(row["method"])] = row
    return grouped


def _eligible_units() -> list[dict[str, Any]]:
    order = {post_id: index for index, post_id in enumerate(development_post_ids(j1_hit_cells()))}
    units: list[dict[str, Any]] = []
    for arm in PAYLOAD_ARMS:
        for path in sorted(TRACED_ARMS.glob(f"*/{arm}.json")):
            row = json.loads(path.read_text(encoding="utf-8"))
            post_id = str(row.get("post_id") or path.parent.name)
            first = str(row.get("first_draft_text") or "").strip()
            accepted = str(row.get("accepted_text") or "").strip()
            if not first or not accepted:
                continue
            units.append(
                {
                    "post_id": post_id,
                    "arm": arm,
                    "first_draft_text": first,
                    "accepted_text": accepted,
                    "texts_differ": first != accepted,
                    "first_draft_exact": row.get("first_draft_exact"),
                    "accepted_exact": row.get("accepted_exact"),
                    "outcome": row.get("outcome"),
                    "order": order.get(post_id, 10_000),
                }
            )
    units.sort(key=lambda item: (item["order"], item["arm"], item["post_id"]))
    return units


def _canary_post_ids(units: list[dict[str, Any]], n_posts: int = 4) -> list[str]:
    differ = [item["post_id"] for item in units if item["texts_differ"]]
    equal = [item["post_id"] for item in units if not item["texts_differ"]]
    selected: list[str] = []
    for pool in (differ, equal):
        for post_id in pool:
            if post_id not in selected:
                selected.append(post_id)
            if len([pid for pid in selected if pid in set(pool)]) >= n_posts // 2:
                break
    for item in units:
        if item["post_id"] not in selected:
            selected.append(item["post_id"])
        if len(selected) >= n_posts:
            break
    return selected[:n_posts]


def _filter_units(units: list[dict[str, Any]], post_ids: set[str] | None) -> list[dict[str, Any]]:
    if post_ids is None:
        return units
    return [item for item in units if item["post_id"] in post_ids]


def _shared_slate_pair(
    *,
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    comments: list[str],
    first: str,
    accepted: str,
    pair_id: str,
) -> tuple[list[str], int, str]:
    blocked_pair = {
        "our_method": {**pair["our_method"], "stegotext": first, "pair_id": pair_id, "post_id": pair["our_method"]["post_id"]},
        "zlg": {**pair["zlg"], "stegotext": accepted, "pair_id": pair_id},
    }
    humans = standout_humans(blocked_pair, comments)
    seed_key = slate_seed_key("standout", str(pair["our_method"]["post_id"]), pair_id)
    rng = random.Random(int(hashlib.sha256(seed_key.encode()).hexdigest()[:8], 16))
    distractors = rng.sample(humans, k=min(9, len(humans)))
    slot = rng.randrange(len(distractors) + 1)
    return distractors, slot, seed_key


def build_tasks(*, post_ids: set[str] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    grouped = _pairs_by_post(load_jsonl(J1_DATA / "paired_rows.jsonl"))
    units = _filter_units(_eligible_units(), post_ids)
    tasks: list[dict[str, Any]] = []
    for unit in units:
        post_id = unit["post_id"]
        pair = grouped.get(post_id)
        if not pair or not {"our_method", "zlg"}.issubset(pair):
            continue
        post, comments = load_post_comments(J1_DATASET, post_id)
        pair_id = f"{pair['our_method']['pair_id']}::{CAMPAIGN}::{unit['arm']}"
        distractors, slot, seed_key = _shared_slate_pair(
            pair=pair,
            post=post,
            comments=comments,
            first=unit["first_draft_text"],
            accepted=unit["accepted_text"],
            pair_id=pair_id,
        )
        if len(distractors) < 9:
            continue
        roles = [("first", unit["first_draft_text"])]
        if unit["texts_differ"]:
            roles.append(("accepted", unit["accepted_text"]))
        else:
            roles = [("equal", unit["accepted_text"])]
        for role, text in roles:
            fake = {
                "our_method": {
                    **pair["our_method"],
                    "stegotext": text,
                    "pair_id": pair_id,
                },
                "zlg": {
                    **pair["zlg"],
                    "stegotext": text,
                    "pair_id": pair_id,
                },
            }
            ours = standout_pair_tasks(fake, post, distractors, slot, seed_key)[0].model_dump()
            ours.update(
                {
                    "arm": unit["arm"],
                    "role": role,
                    "texts_differ": unit["texts_differ"],
                    "first_draft_exact": unit["first_draft_exact"],
                    "accepted_exact": unit["accepted_exact"],
                    "campaign": CAMPAIGN,
                    "carrier_text": text,
                }
            )
            tasks.append(ours)
    return units, tasks


def _hit(row: dict[str, Any]) -> bool | None:
    if row.get("error"):
        return None
    inserted = int(row["answer"]["inserted_index"])
    return row.get("result", {}).get("inserted_index") == inserted


def summarize(judgments: list[dict[str, Any]]) -> dict[str, Any]:
    by_arm_role: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "hit": 0, "errors": 0, "ok": 0})
    paired: dict[tuple[str, str], dict[str, bool | None]] = {}
    for row in judgments:
        arm = str(row.get("arm") or "?")
        role = str(row.get("role") or "?")
        key = f"{arm}:{role}"
        bucket = by_arm_role[key]
        bucket["n"] += 1
        hit = _hit(row)
        if hit is None:
            bucket["errors"] += 1
            continue
        bucket["ok"] += 1
        bucket["hit"] += int(hit)
        post_id = str(row.get("post_id") or "")
        if role == "equal":
            paired.setdefault((post_id, arm), {})["first"] = hit
            paired[(post_id, arm)]["accepted"] = hit
            paired[(post_id, arm)]["equal"] = True
        else:
            paired.setdefault((post_id, arm), {})[role] = hit
            paired[(post_id, arm)]["equal"] = False
    by_arm_role_out = {}
    for key, bucket in sorted(by_arm_role.items()):
        ok = bucket["ok"]
        by_arm_role_out[key] = {**bucket, "rate": round(bucket["hit"] / ok, 4) if ok else None}
    both = [row for row in paired.values() if row.get("first") is not None and row.get("accepted") is not None]

    def _overlap(rows: list[dict[str, bool | None]]) -> dict[str, Any]:
        first_hits = sum(1 for row in rows if row["first"])
        accepted_hits = sum(1 for row in rows if row["accepted"])
        return {
            "n_pairs": len(rows),
            "both_hit": sum(1 for row in rows if row["first"] and row["accepted"]),
            "first_only": sum(1 for row in rows if row["first"] and not row["accepted"]),
            "accepted_only": sum(1 for row in rows if row["accepted"] and not row["first"]),
            "neither": sum(1 for row in rows if not row["first"] and not row["accepted"]),
            "first_hit_n": first_hits,
            "accepted_hit_n": accepted_hits,
            "first_rate": round(first_hits / len(rows), 4) if rows else None,
            "accepted_rate": round(accepted_hits / len(rows), 4) if rows else None,
        }

    overlap = _overlap(both)
    overlap["n_equal_text_pairs"] = sum(1 for row in both if row.get("equal"))
    overlap["n_differ_pairs"] = sum(1 for row in both if not row.get("equal"))
    differ_rows = [row for row in both if not row.get("equal")]
    equal_rows = [row for row in both if row.get("equal")]
    return {
        "n_rows": len(judgments),
        "campaign": CAMPAIGN,
        "note": "Not pooled with g0_g3_live_20260919 J1.",
        "by_arm_role": by_arm_role_out,
        "paired": overlap,
        "paired_differ": _overlap(differ_rows),
        "paired_equal": _overlap(equal_rows),
    }


def _judge(directory: Path, tasks: list[dict[str, Any]], args: argparse.Namespace) -> dict[str, Any]:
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
        tasks, template, prompt_hash, schema_hash, config, WREN_PROTOCOL_VERSION, REPEAT_ID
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
    summary["pending_this_call"] = len(pending)
    summary["n_tasks"] = len(tasks)
    _write_json(directory / "j1_summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--stage", choices=("canary", "screen"), default="screen")
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--model", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-workers", type=int, default=2)
    args = parser.parse_args()
    units_all = _eligible_units()
    canary_ids = _canary_post_ids(units_all, 4)
    post_ids = set(canary_ids) if args.stage == "canary" else None
    units, tasks = build_tasks(post_ids=post_ids)
    directory = Path(args.run_dir)
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {
        "stage": args.stage,
        "campaign": CAMPAIGN,
        "arms_dir": str(TRACED_ARMS),
        "n_units": len(units),
        "n_tasks": len(tasks),
        "n_differ": sum(1 for item in units if item["texts_differ"]),
        "n_equal": sum(1 for item in units if not item["texts_differ"]),
        "post_ids": sorted({item["post_id"] for item in units}),
        "canary_post_ids": canary_ids,
        "note": "Shared slate for first vs accepted. Not g0_g3_live_20260919.",
    }
    _write_json(directory / "subset_manifest.json", manifest)
    counts: dict[str, int] = {}
    for task in tasks:
        counts[f"{task.get('arm')}:{task.get('role')}"] = counts.get(f"{task.get('arm')}:{task.get('role')}", 0) + 1
    _write_json(directory / "task_count.json", {"n_tasks": len(tasks), "by_arm_role": counts})
    if args.dry_run:
        print(json.dumps({"dry_run": True, **manifest, "by_arm_role": counts}, ensure_ascii=False))
        return 0
    summary = _judge(directory, tasks, args)
    print(json.dumps({**manifest, **summary}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
