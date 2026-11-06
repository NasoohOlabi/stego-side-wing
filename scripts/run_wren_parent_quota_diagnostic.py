#!/usr/bin/env python3
"""W3 leftover: parent-quota eligibility on frozen LUCID candidates, no generation."""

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

from services.wren_g0_g3 import j1_our_rows, post_from_source_row, source_item  # noqa: E402
from services.wren_parent_fit import (  # noqa: E402
    PARENT_QUOTAS,
    freeze_parent_codebook,
    lucid_candidates_from_raw,
    parent_quota_capacity,
)
from workflows.utils.lucid_tangent_db import post_context_text  # noqa: E402
from workflows.utils.text_utils import flatten_comments  # noqa: E402

SPLIT = _REPO_ROOT / "docs/reports/project-wren/wren_split.json"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _parents(post: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for comment in flatten_comments(post.get("comments")):
        body = " ".join(str(comment.get("body") or "").split())
        parent_id = str(comment.get("id") or comment.get("name") or "")
        if not body or not parent_id or parent_id in seen:
            continue
        seen.add(parent_id)
        out.append((parent_id, body))
    return out


def _candidates(item: dict[str, Any]) -> list[Any]:
    post = item.get("post") if isinstance(item.get("post"), dict) else {}
    report = post.get("lucid_tangents_db_report") if isinstance(post, dict) else None
    if isinstance(report, dict):
        return lucid_candidates_from_raw(list(report.get("candidates") or []))
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=48)
    parser.add_argument("--pool", choices=("screen_48", "diagnosis_pool"), default="screen_48")
    args = parser.parse_args()
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    split = json.loads(SPLIT.read_text(encoding="utf-8"))
    post_ids = list(split[args.pool])[: args.limit]
    our_rows = j1_our_rows()
    out_path = run_dir / "parent_quota.jsonl"
    rows: list[dict[str, Any]] = []
    for post_id in post_ids:
        source_row = our_rows.get(post_id)
        if not source_row:
            continue
        item = source_item(source_row)
        post = post_from_source_row(source_row)
        candidates = _candidates(item)
        parents = _parents(post)
        post_context = post_context_text(post)
        eligible: dict[str, int] = {}
        for quota in PARENT_QUOTAS:
            n_ok = 0
            for parent_id, body in parents:
                frozen = freeze_parent_codebook(
                    post_id, parent_id, body, post_context, candidates, quota
                )
                n_ok += int(frozen.eligible)
            eligible[str(quota)] = n_ok
        row = {
            "post_id": post_id,
            "n_candidates": len(candidates),
            "n_parent_comments": len(parents),
            "eligible_parents": eligible,
            "capacity": {
                str(quota): parent_quota_capacity(count, quota)
                for quota, count in ((q, eligible[str(q)]) for q in PARENT_QUOTAS)
            },
        }
        rows.append(row)
        with out_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary = {
        "n_posts": len(rows),
        "pool": args.pool,
        "mean_parents": round(sum(row["n_parent_comments"] for row in rows) / len(rows), 2)
        if rows
        else None,
        "posts_with_any_eligible": {
            str(quota): sum(int(row["eligible_parents"][str(quota)] > 0) for row in rows)
            for quota in PARENT_QUOTAS
        },
        "mean_eligible_parents": {
            str(quota): round(
                sum(row["eligible_parents"][str(quota)] for row in rows) / len(rows), 2
            )
            if rows
            else None
            for quota in PARENT_QUOTAS
        },
        "mean_capacity_bits": {
            str(quota): round(sum(row["capacity"][str(quota)] for row in rows) / len(rows), 2)
            if rows
            else None
            for quota in PARENT_QUOTAS
        },
        "note": (
            "Eligibility uses the frozen post-wide LUCID candidate pool scored against "
            "each actual comment body as parent_context. No new angles were generated. "
            "Underfull parents are ineligible. Bits are floor(log2(C))+floor(log2(K))."
        ),
    }
    _write_json(run_dir / "parent_quota_summary.json", summary)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
