"""Build W5 independent J1 slates for the frozen 48-post screen. Does not call a judge."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.judge_slate_service import (  # noqa: E402
    build_standout,
    build_standout_variant,
    load_post_comments,
)
from services.wren_experiment import dump_jsonl  # noqa: E402

J1 = ROOT / (
    "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
    "/comparison_dataset"
)
DATASET = J1.parent / "dataset"
SPLIT = ROOT / "docs/reports/project-wren/wren_split.json"
VARIANTS = (("original", None, 0), ("slate-b", "b", 1), ("slate-c", "c", 2))


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _pairs(screen: set[str]) -> list[dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in _load(J1 / "paired_rows.jsonl"):
        if str(row.get("post_id")) not in screen:
            continue
        grouped.setdefault(str(row["pair_id"]), {})[str(row["method"])] = row
    return [
        pair
        for pair in grouped.values()
        if {"our_method", "zlg"}.issubset(pair) and str(pair["our_method"]["post_id"]) in screen
    ]


def _tasks_for(pair: dict[str, dict[str, Any]], name: str, slate_id: str | None, shift: int) -> list[dict[str, Any]]:
    post_id = str(pair["our_method"]["post_id"])
    post, comments = load_post_comments(DATASET, post_id)
    if len(comments) < 9:
        return []
    built = (
        build_standout(pair, post, comments)
        if slate_id is None
        else build_standout_variant(pair, post, comments, slate_id=slate_id, slot_shift=shift)
    )
    rows = []
    for task in built:
        payload = task.model_dump()
        payload["slate_variant"] = name
        rows.append(payload)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=str(ROOT / "docs/reports/project-wren/w5_slates"),
    )
    args = parser.parse_args()
    screen = set(json.loads(SPLIT.read_text(encoding="utf-8"))["screen_48"])
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    skipped = 0
    for pair in _pairs(screen):
        before = len(rows)
        for name, slate_id, shift in VARIANTS:
            rows.extend(_tasks_for(pair, name, slate_id, shift))
        if len(rows) == before:
            skipped += 1
    (out / "tasks.jsonl").write_text(dump_jsonl(rows), encoding="utf-8")
    manifest = {
        "n_tasks": len(rows),
        "skipped_short_slates": skipped,
        "variants": [item[0] for item in VARIANTS],
        "judge_not_run": True,
        "primary_protocol": "j1-standout-v1",
        "also_defined": ["j1-parent-aware-v1", "j1-unconstrained-authorship-v1", "pointwise-hvg-v1"],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
