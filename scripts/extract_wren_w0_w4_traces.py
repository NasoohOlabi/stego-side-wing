#!/usr/bin/env python3
"""Extract W0/W4 candidate texts + costs from existing artifacts; optional 4-post trace canary."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "scripts"))

from services.wren_experiment import dump_jsonl  # noqa: E402
from services.wren_g0_g3 import (  # noqa: E402
    WrenArmSpec,
    development_post_ids,
    frozen_payload,
    j1_hit_cells,
    j1_our_rows,
    post_from_source_row,
    source_item,
)
from workflows.pipelines.stego import StegoPipeline  # noqa: E402

import run_wren_g0_g3_pilot as g0g3  # noqa: E402

G0G3_ARMS = _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms"
ANSWERS = _REPO_ROOT / "docs/reports/project-wren/answers"
G1 = WrenArmSpec(name="G1", prompt_style="natural", payload_bearing=True, verify_receiver=True)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _has_full_text(value: Any) -> bool:
    if isinstance(value, str) and len(value.strip()) > 160:
        return True
    if isinstance(value, list):
        return any(_has_full_text(item) for item in value)
    if isinstance(value, dict):
        keys = " ".join(value.keys())
        if "candidate_traces" in value and value.get("candidate_traces"):
            return True
        if any(token in keys.lower() for token in ("candidate_text", "encoded_results", "texts")):
            return _has_full_text(list(value.values()))
        return False
    return False


def _walk_arm_json(root: Path) -> dict[str, Any]:
    n = 0
    with_count = 0
    with_text = 0
    with_cost = 0
    sample_missing: list[str] = []
    for path in sorted(root.glob("*/*.json")):
        n += 1
        row = json.loads(path.read_text(encoding="utf-8"))
        if row.get("candidate_count") is not None:
            with_count += 1
        if _has_full_text(row) or row.get("candidate_traces"):
            with_text += 1
        cost = row.get("cost") or row.get("llm_timings")
        if cost:
            with_cost += 1
        elif len(sample_missing) < 5:
            sample_missing.append(str(path.relative_to(root)))
    return {
        "n_arm_files": n,
        "with_candidate_count": with_count,
        "with_full_candidate_texts": with_text,
        "with_costs_or_timings": with_cost,
        "sample_missing": sample_missing,
    }


def extract_existing() -> dict[str, Any]:
    rows = j1_our_rows()
    hist: dict[str, Any] = {"n_source_files": 0, "with_sender_audit": 0, "with_full_candidate_texts": 0, "with_llm_timings": 0}
    walls: list[int] = []
    models: set[str] = set()
    for row in rows.values():
        try:
            item = source_item(row)
        except Exception:
            continue
        hist["n_source_files"] += 1
        embedding = item.get("embedding") or {}
        audit = embedding.get("senderAudit") or item.get("sender_audit") or {}
        if audit:
            hist["with_sender_audit"] += 1
        details = (audit.get("candidate_validation") or {}).get("validationDetails") or {}
        cands = details.get("candidates") if isinstance(details, dict) else None
        if isinstance(cands, list) and any(str(item.get("text") or "").strip() for item in cands if isinstance(item, dict)):
            hist["with_full_candidate_texts"] += 1
        timings = audit.get("llm_timings") if isinstance(audit, dict) else None
        if isinstance(timings, list) and timings:
            hist["with_llm_timings"] += 1
            for item in timings:
                if not isinstance(item, dict):
                    continue
                walls.append(int(item.get("llm_wall_ms") or item.get("elapsed_ms") or 0))
                if item.get("model"):
                    models.add(str(item["model"]))
    if walls:
        hist["llm_wall_ms"] = {
            "n": len(walls),
            "sum": sum(walls),
            "mean": round(sum(walls) / len(walls), 1),
            "min": min(walls),
            "max": max(walls),
            "token_counts_present": False,
        }
    hist["models"] = sorted(models)
    payload = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "historical_source_files": hist,
        "g0_g3_live_arms": _walk_arm_json(G0G3_ARMS),
        "note": (
            "Live G0-G3 stores candidate_count only. Historical senderAudit stores accepted index "
            "and usually text_preview, not the rejected pool. A 4-post keep-traces canary fills the gap."
        ),
    }
    _write_json(ANSWERS / "w0_w4_trace_extract.json", payload)
    return payload


def run_canary(run_dir: Path, limit: int) -> dict[str, Any]:
    cells = j1_hit_cells()
    rows = j1_our_rows()
    post_ids = [post_id for post_id in development_post_ids(cells, limit=limit) if post_id in rows]
    run_dir.mkdir(parents=True, exist_ok=True)
    os.environ["WORKFLOW_ENCODING_PROFILE"] = "balanced"
    os.environ["WORKFLOW_STEGO_GENERATION_MODE"] = "model"
    pipeline = StegoPipeline()
    attempts: list[dict[str, Any]] = []
    for post_id in post_ids:
        path = run_dir / "arms" / post_id / "G1_TRACE.json"
        if path.exists():
            attempts.append(json.loads(path.read_text(encoding="utf-8")))
            continue
        post = post_from_source_row(rows[post_id])
        timings: list[dict[str, Any]] = []
        try:
            g0g3.force_model_generation()
            augmentation, samples, selected = g0g3.prepare_shared(pipeline, post, frozen_payload(post_id))
            groups = pipeline.generate_candidate_groups(
                samples=samples,
                post_augmentation=augmentation,
                selected_angle=selected,
                prompt_style=G1.prompt_style,
                encode_run_id=uuid4().hex,
                llm_timings=timings,
            )
            attempt = g0g3.finish_arm(pipeline, G1, post_id, augmentation, selected, groups)
            dumped = attempt
            traces = []
            order = 0
            for group_i, group in enumerate(groups):
                for cand_i, text in enumerate(group.get("texts") or []):
                    traces.append(
                        {
                            "order": order,
                            "group_index": group_i,
                            "candidate_index": cand_i,
                            "text": str(text or "").strip(),
                        }
                    )
                    order += 1
            dumped.update(
                {
                    "arm": "G1_TRACE",
                    "candidate_traces": traces,
                    "llm_timings": timings,
                    "cost": {
                        "llm_calls": len(timings),
                        "llm_wall_ms_sum": sum(
                            int(item.get("elapsed_ms") or item.get("llm_wall_ms") or 0) for item in timings
                        ),
                        "prompt_tokens_sum": sum(
                            int(item.get("prompt_tokens") or item.get("input_tokens") or 0) for item in timings
                        ),
                        "completion_tokens_sum": sum(
                            int(item.get("completion_tokens") or item.get("output_tokens") or 0) for item in timings
                        ),
                    },
                }
            )
        except Exception as exc:
            dumped = {
                "post_id": post_id,
                "arm": "G1_TRACE",
                "outcome": "generation_failure",
                "error": str(exc),
                "first_draft_text": "",
                "accepted_text": "",
                "candidate_traces": [],
                "llm_timings": timings,
                "cost": {
                    "llm_calls": len(timings),
                    "llm_wall_ms_sum": sum(
                        int(item.get("elapsed_ms") or item.get("llm_wall_ms") or 0) for item in timings
                    ),
                },
            }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dumped, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        attempts.append(dumped)
    summary = {
        "n_posts": len(post_ids),
        "n_with_traces": sum(1 for row in attempts if row.get("candidate_traces")),
        "n_with_costs": sum(1 for row in attempts if row.get("cost")),
        "exact_n": sum(1 for row in attempts if row.get("accepted_exact") is True),
        "run_dir": str(run_dir),
    }
    (run_dir / "attempts.jsonl").write_text(dump_jsonl(attempts), encoding="utf-8")
    _write_json(run_dir / "summary.json", summary)
    _write_json(ANSWERS / "w0_w4_trace_canary_summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract-only", action="store_true")
    parser.add_argument("--canary", action="store_true")
    parser.add_argument("--run-dir", default=str(_REPO_ROOT / "metrics/experiments/wren/w4/trace_canary_20260919"))
    parser.add_argument("--limit", type=int, default=4)
    args = parser.parse_args()
    extracted = extract_existing()
    print(json.dumps({"extract": extracted}, ensure_ascii=False))
    if args.extract_only or not args.canary:
        return 0
    summary = run_canary(Path(args.run_dir), args.limit)
    print(json.dumps({"canary": summary}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
