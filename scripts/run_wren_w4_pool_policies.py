#!/usr/bin/env python3
"""W4-pool policies on existing conversational candidate traces (no new generation)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
import sys

if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from services.wren_acceptance import WrenDraftTrace, select_by_policy  # noqa: E402
from services.wren_g0_g3 import (  # noqa: E402
    development_post_ids,
    j1_hit_cells,
    j1_our_rows,
    load_jsonl,
    post_from_source_row,
)
from services.wren_parent_fit import conversational_parent_codebook  # noqa: E402
from workflows.pipelines.decode import DecodePipeline  # noqa: E402

CONV = _REPO_ROOT / "metrics/experiments/wren/w3/conversational_k8_20260919/arms"
POLICIES = (
    "first_draft",
    "seeded_random_draft",
    "all_exact_decodable",
    "existing_selected",
    "seeded_random_accepted",
)
SEED = 20260919


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _exact(pipeline: DecodePipeline, text: str, angles: list[dict[str, Any]], expected: int | None) -> bool:
    if not text or expected is None:
        return False
    try:
        idx = pipeline.decode(stego_text=text, angles=angles, strict_mode=True)
        if idx != expected:
            idx = pipeline.decode(stego_text=text, angles=angles, strict_mode=False)
        return idx == expected
    except Exception:
        return False


def run(*, run_dir: Path, limit: int) -> dict[str, Any]:
    cells = j1_hit_cells()
    rows = j1_our_rows()
    post_ids = [post_id for post_id in development_post_ids(cells, limit=limit) if post_id in rows]
    run_dir.mkdir(parents=True, exist_ok=True)
    out_path = run_dir / "attempts.jsonl"
    done = {str(row["post_id"]) for row in load_jsonl(out_path)}
    pipeline: DecodePipeline | None = None
    attempts = load_jsonl(out_path)
    for post_id in post_ids:
        if post_id in done:
            continue
        arm_path = CONV / post_id / "CONV8_f0.json"
        if not arm_path.exists():
            continue
        arm = json.loads(arm_path.read_text(encoding="utf-8"))
        traces_raw = arm.get("candidate_traces") or []
        expected = arm.get("selected_angle_idx")
        expected_i = int(expected) if isinstance(expected, int) else None
        accepted_text = str(arm.get("accepted_text") or "").strip()
        record: dict[str, Any] = {
            "post_id": post_id,
            "n_traces": len(traces_raw),
            "selected_angle_idx": expected_i,
            "policies": {},
            "error": "" if traces_raw else "no_traces",
        }
        if not traces_raw:
            attempts.append(record)
            with out_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            continue
        try:
            post = post_from_source_row(rows[post_id])
            parent_id = str(arm.get("selected_parent_id") or "")
            _artifact, angles = conversational_parent_codebook(
                post, post_id=post_id, parent_id=parent_id, quota=8
            )
            if not angles:
                post_angles = post.get("angles")
                angles = post_angles if isinstance(post_angles, list) else []
            if pipeline is None:
                pipeline = DecodePipeline()
            known: dict[str, bool] = {}
            first_text = str(arm.get("first_draft_text") or "").strip()
            if first_text and isinstance(arm.get("first_draft_exact"), bool):
                known[first_text] = bool(arm["first_draft_exact"])
            if accepted_text and isinstance(arm.get("accepted_exact"), bool):
                known[accepted_text] = bool(arm["accepted_exact"])
            drafts: list[WrenDraftTrace] = []
            for item in traces_raw:
                text = str(item.get("text") or "").strip()
                if text in known:
                    exact = known[text]
                else:
                    exact = _exact(pipeline, text, angles, expected_i)
                    known[text] = exact
                drafts.append(
                    WrenDraftTrace(
                        order=int(item.get("order") or 0),
                        group_index=int(item.get("group_index") or 0),
                        candidate_index=int(item.get("candidate_index") or 0),
                        text=text,
                        exact_decode=exact,
                        accepted=bool(accepted_text) and text == accepted_text,
                    )
                )
        except Exception as exc:
            record["error"] = str(exc)
            attempts.append(record)
            with out_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            continue
        for policy in POLICIES:
            chosen = select_by_policy(drafts, policy, seed=SEED)
            record["policies"][policy] = {
                "text": chosen.text if chosen else "",
                "exact": bool(chosen.exact_decode) if chosen else False,
                "order": chosen.order if chosen else None,
            }
        attempts.append(record)
        with out_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    by_policy: dict[str, dict[str, int]] = {
        policy: {"n": 0, "exact_n": 0} for policy in POLICIES
    }
    for row in attempts:
        for policy, payload in (row.get("policies") or {}).items():
            by_policy.setdefault(policy, {"n": 0, "exact_n": 0})
            by_policy[policy]["n"] += 1
            by_policy[policy]["exact_n"] += int(bool(payload.get("exact")))
    rates = {
        key: {**bucket, "exact_rate": round(bucket["exact_n"] / bucket["n"], 4) if bucket["n"] else None}
        for key, bucket in by_policy.items()
    }
    summary = {"n_posts": len(attempts), "by_policy": rates, "run_dir": str(run_dir)}
    _write_json(run_dir / "summary.json", summary)
    _write_json(_REPO_ROOT / "docs/reports/project-wren/answers/w4_pool_policy_summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(run(run_dir=Path(args.run_dir), limit=args.limit), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
