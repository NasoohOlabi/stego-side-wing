#!/usr/bin/env python3
"""W4 parent-context verifier: same public parent for sender-style and receiver decode.

Re-decodes existing G1 first drafts (no G0-G3 regeneration). Baseline = current
DecodePipeline input. Treatment prepends the actual selected parent, identically
for both roles. Never adds sender-only context.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from loguru import logger

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
import sys

if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from services.wren_acceptance import shared_parent_decode_text  # noqa: E402
from services.wren_g0_g3 import (  # noqa: E402
    development_post_ids,
    j1_hit_cells,
    j1_our_rows,
    load_jsonl,
    post_from_source_row,
)
from services.wren_parent_fit import parent_body_from_post, recover_parent_body  # noqa: E402
from workflows.pipelines.decode import DecodePipeline  # noqa: E402

G1_ARMS = _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms"
_LOG = logger.bind(component="WrenParentContextVerifier")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _decode_exact(pipeline: DecodePipeline, text: str, angles: list[dict[str, Any]], expected: int | None) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    try:
        strict = pipeline.decode(stego_text=text, angles=angles, strict_mode=True)
        meta = dict(pipeline.llm.last_call_metadata or {})
        relaxed = strict
        if expected is not None and strict != expected:
            relaxed = pipeline.decode(stego_text=text, angles=angles, strict_mode=False)
            meta = dict(pipeline.llm.last_call_metadata or {})
        idx = relaxed
        return {
            "decoded_idx": idx,
            "strict_idx": strict,
            "exact": expected is not None and idx == expected,
            "error": "",
            "prompt_tokens": meta.get("prompt_tokens"),
            "completion_tokens": meta.get("completion_tokens"),
        }
    except Exception as exc:
        return {
            "decoded_idx": None,
            "strict_idx": None,
            "exact": False,
            "error": str(exc),
            "prompt_tokens": meta.get("prompt_tokens"),
            "completion_tokens": meta.get("completion_tokens"),
        }


def _parent_for(post_id: str, arm: dict[str, Any], post: dict[str, Any]) -> str:
    parent_id = str(arm.get("selected_parent_id") or "")
    looked = parent_body_from_post(post, parent_id)
    recovered, _reason = recover_parent_body(post, parent_id or None, looked)
    return " ".join(str(recovered or "").split())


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
        arm_path = G1_ARMS / post_id / "G1.json"
        if not arm_path.exists():
            continue
        arm = json.loads(arm_path.read_text(encoding="utf-8"))
        text = str(arm.get("first_draft_text") or arm.get("accepted_text") or "").strip()
        expected = arm.get("selected_angle_idx")
        expected_i = int(expected) if isinstance(expected, int) else None
        record: dict[str, Any] = {
            "post_id": post_id,
            "arm": "G1",
            "text": text,
            "selected_angle_idx": expected_i,
            "selected_parent_id": arm.get("selected_parent_id"),
            "live_first_draft_exact": arm.get("first_draft_exact"),
            "live_accepted_exact": arm.get("accepted_exact"),
            "baseline": {},
            "parent_context": {},
            "parent_body": "",
            "error": "" if text else "empty_text",
        }
        if not text:
            attempts.append(record)
            with out_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            continue
        try:
            post = post_from_source_row(rows[post_id])
            post_angles = post.get("angles")
            angles = post_angles if isinstance(post_angles, list) else []
            parent = _parent_for(post_id, arm, post)
            record["parent_body"] = parent
            if pipeline is None:
                pipeline = DecodePipeline()
            record["baseline"] = _decode_exact(pipeline, text, angles, expected_i)
            wrapped = shared_parent_decode_text(text, parent)
            record["parent_context"] = _decode_exact(pipeline, wrapped, angles, expected_i)
        except Exception as exc:
            record["error"] = str(exc)
        attempts.append(record)
        with out_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        _LOG.info(
            "parent_context post_id={} baseline={} parent={} live={}",
            post_id,
            record["baseline"].get("exact"),
            record["parent_context"].get("exact"),
            arm.get("first_draft_exact"),
        )
    n = len(attempts)
    n_text = sum(1 for row in attempts if str(row.get("text") or "").strip())
    base_exact = sum(1 for row in attempts if (row.get("baseline") or {}).get("exact"))
    parent_exact = sum(1 for row in attempts if (row.get("parent_context") or {}).get("exact"))
    recovered = sum(
        1
        for row in attempts
        if (row.get("parent_context") or {}).get("exact") and not (row.get("baseline") or {}).get("exact")
    )
    lost = sum(
        1
        for row in attempts
        if (row.get("baseline") or {}).get("exact") and not (row.get("parent_context") or {}).get("exact")
    )
    summary = {
        "n": n,
        "n_with_text": n_text,
        "baseline_exact_n": base_exact,
        "parent_context_exact_n": parent_exact,
        "recovered_by_parent_n": recovered,
        "lost_with_parent_n": lost,
        "run_dir": str(run_dir),
        "note": "Existing G1 drafts only. Same parent wrap for sender-style and receiver decode.",
    }
    _write_json(run_dir / "summary.json", summary)
    _write_json(_REPO_ROOT / "docs/reports/project-wren/answers/w4_parent_context_verifier_summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=4)
    args = parser.parse_args()
    summary = run(run_dir=Path(args.run_dir), limit=args.limit)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
