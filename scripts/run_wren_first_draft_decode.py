#!/usr/bin/env python3
"""W4 leftover: DecodePipeline on first-draft text that differs from the accepted carrier."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from services.wren_g0_g3 import (  # noqa: E402
    j1_our_rows,
    load_jsonl,
    post_from_source_row,
    selected_angle_idx,
    source_item,
)
from workflows.pipelines.decode import DecodePipeline  # noqa: E402

ARM_ROOTS = (
    _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms",
    _REPO_ROOT / "metrics/experiments/wren/g4_g5_barb/g4_g5_barb_screen48_20260919/arms",
)
PAYLOAD_ARMS = ("G1", "G3", "G5", "BARB")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _arm_paths() -> list[Path]:
    paths: list[Path] = []
    for root in ARM_ROOTS:
        if not root.exists():
            continue
        for arm in PAYLOAD_ARMS:
            paths.extend(sorted(root.glob(f"*/{arm}.json")))
    return paths


def _decode_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_arm: dict[str, dict[str, int]] = {}
    for row in rows:
        bucket = by_arm.setdefault(
            str(row["arm"]),
            {
                "n": 0,
                "text_differs_n": 0,
                "decoded_n": 0,
                "first_draft_exact_n": 0,
                "accepted_exact_n": 0,
                "copied_from_accepted_n": 0,
            },
        )
        bucket["n"] += 1
        bucket["text_differs_n"] += int(bool(row.get("text_differs")))
        bucket["decoded_n"] += int(bool(row.get("decoded")))
        bucket["first_draft_exact_n"] += int(bool(row.get("first_draft_exact")))
        bucket["accepted_exact_n"] += int(bool(row.get("accepted_exact")))
        bucket["copied_from_accepted_n"] += int(bool(row.get("copied_from_accepted")))
    rates = {
        key: {**bucket, "first_draft_exact_rate": bucket["first_draft_exact_n"] / bucket["n"] if bucket["n"] else None}
        for key, bucket in by_arm.items()
    }
    return {"n_rows": len(rows), "by_arm": rates}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--decode-diffs-only", action="store_true", default=True)
    parser.add_argument("--all-first-drafts", action="store_true")
    args = parser.parse_args()
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    out_path = run_dir / "first_draft_decode.jsonl"
    done = {(str(row["post_id"]), str(row["arm"])) for row in load_jsonl(out_path)}
    our_rows = j1_our_rows()
    pipeline: DecodePipeline | None = None
    paths = _arm_paths()
    if args.limit:
        paths = paths[: args.limit]
    rows = load_jsonl(out_path)
    for path in paths:
        arm_row = json.loads(path.read_text(encoding="utf-8"))
        post_id = str(arm_row.get("post_id") or path.parent.name)
        arm = str(arm_row.get("arm") or path.stem)
        key = (post_id, arm)
        if key in done:
            continue
        first = str(arm_row.get("first_draft_text") or "").strip()
        accepted = str(arm_row.get("accepted_text") or "").strip()
        differs = bool(first) and first != accepted
        expected = arm_row.get("selected_angle_idx")
        if expected is None and post_id in our_rows:
            expected = selected_angle_idx(source_item(our_rows[post_id]))
        decoded_idx: int | None = None
        error = ""
        copied = False
        decoded = False
        if not first:
            exact = False
        elif not differs and not args.all_first_drafts:
            exact = bool(arm_row.get("accepted_exact"))
            copied = True
        else:
            if pipeline is None:
                pipeline = DecodePipeline()
            try:
                source = our_rows[post_id]
                post = post_from_source_row(source)
                angles = post.get("angles") if isinstance(post.get("angles"), list) else []
                decoded_idx = pipeline.decode(first, angles) if angles else None
                decoded = True
            except Exception as exc:
                error = str(exc)
            exact = (
                decoded_idx is not None
                and expected is not None
                and decoded_idx == expected
            )
        row = {
            "post_id": post_id,
            "arm": arm,
            "text_differs": differs,
            "copied_from_accepted": copied,
            "decoded": decoded,
            "expected_idx": expected,
            "decoded_idx": decoded_idx,
            "first_draft_exact": exact,
            "accepted_exact": arm_row.get("accepted_exact"),
            "logged_first_draft_exact": arm_row.get("first_draft_exact"),
            "error": error,
        }
        rows.append(row)
        done.add(key)
        with out_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary = _decode_summary(rows)
    _write_json(run_dir / "first_draft_decode_summary.json", summary)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
