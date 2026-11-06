#!/usr/bin/env python3
"""W3 conversational-distinction codebook (sibling replies, not frozen LUCID) then G1+J1."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from loguru import logger

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import run_wren_g0_g3_j1 as g0g3_j1  # noqa: E402
import run_wren_g0_g3_pilot as g0g3  # noqa: E402

from infrastructure.json_logging import configure_api_logging  # noqa: E402
from services.wren_experiment import dump_jsonl, floor_log2  # noqa: E402
from services.wren_g0_g3 import (  # noqa: E402
    WrenArmSpec,
    development_post_ids,
    frozen_payload,
    j1_hit_cells,
    j1_our_rows,
    load_jsonl,
    post_from_source_row,
    source_item,
)
from services.wren_parent_fit import (  # noqa: E402
    consume_quota_bits,
    conversational_parent_codebook,
    flatten_comments,
    post_with_parent_codebook,
    selected_parent_from_chain,
)
from workflows.contracts import PostAugmentation  # noqa: E402
from workflows.pipelines.stego import StegoPipeline  # noqa: E402
from workflows.utils.stego_codec import build_dictionary, compress_payload  # noqa: E402

_LOG = logger.bind(component="WrenConversationalCodebook")
G1 = WrenArmSpec(name="G1", prompt_style="natural", payload_bearing=True, verify_receiver=True)
G1_ARMS = _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms"
PAYLOAD_BITS = 32
QUOTA = 8


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _arm_path(run_dir: Path, post_id: str, frame: int) -> Path:
    return run_dir / "arms" / post_id / f"CONV8_f{frame}.json"


def _historical_parent(post_id: str, row: dict[str, Any], post: dict[str, Any]) -> str:
    g1_path = G1_ARMS / post_id / "G1.json"
    parent_id = ""
    if g1_path.exists():
        parent_id = str(json.loads(g1_path.read_text(encoding="utf-8")).get("selected_parent_id") or "")
    item = source_item(row)
    chain = ((item.get("embedding") or {}).get("commentEmbedding") or {}).get("pickedCommentChain")
    source_id, _source_body = selected_parent_from_chain(chain)
    return parent_id or (source_id or "") or "frozen-parent"


def _force_parent_chain(augmentation: PostAugmentation, parent: dict[str, Any]) -> PostAugmentation:
    copied: PostAugmentation = json.loads(json.dumps(augmentation))
    comment = copied.setdefault("commentEmbedding", {})
    comment["pickedCommentChain"] = [parent]
    comment["targetType"] = "comment"
    return copied


def _eligible_parents(run_dir: Path, post: dict[str, Any], post_id: str) -> list[dict[str, Any]]:
    cache = run_dir / "eligibility" / f"{post_id}_K{QUOTA}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    records: list[dict[str, Any]] = []
    for comment in flatten_comments(post.get("comments")):
        parent_id = str(comment.get("id") or comment.get("name") or "")
        body = " ".join(str(comment.get("body") or "").split())
        if not parent_id or not body:
            continue
        artifact, angles = conversational_parent_codebook(
            post, post_id=post_id, parent_id=parent_id, quota=QUOTA
        )
        if artifact.eligible:
            records.append(
                {
                    "parent_id": parent_id,
                    "body": body,
                    "content_hash": artifact.content_hash,
                    "n_angles": len(angles),
                }
            )
    records.sort(key=lambda item: str(item["parent_id"]))
    _write_json(cache, records)
    return records


def _cost(timings: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "llm_calls": len(timings),
        "llm_wall_ms_sum": sum(
            int(item.get("elapsed_ms") or item.get("llm_wall_ms") or 0) for item in timings
        ),
        "prompt_tokens_sum": sum(int(item.get("prompt_tokens") or item.get("input_tokens") or 0) for item in timings),
        "completion_tokens_sum": sum(
            int(item.get("completion_tokens") or item.get("output_tokens") or 0) for item in timings
        ),
    }


def _generate_frame(
    pipeline: StegoPipeline,
    *,
    run_dir: Path,
    post_id: str,
    row: dict[str, Any],
    frame: int,
    keep_traces: bool,
) -> dict[str, Any]:
    path = _arm_path(run_dir, post_id, frame)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    post = post_from_source_row(row)
    hist_id = _historical_parent(post_id, row, post)
    eligible = _eligible_parents(run_dir, post, post_id)
    recoverable = floor_log2(len(eligible)) + floor_log2(QUOTA)
    payload: dict[str, Any] = {
        "post_id": post_id,
        "arm": "CONV8",
        "quota": QUOTA,
        "frame": frame,
        "codebook_kind": "conversational_sibling_replies",
        "historical_parent_id": hist_id,
        "eligible_parent_n": len(eligible),
        "parent_bits": floor_log2(len(eligible)),
        "angle_bits": floor_log2(QUOTA),
        "recoverable_bits": recoverable,
        "frames_for_32bit_payload": max(1, math.ceil(PAYLOAD_BITS / max(recoverable, 1))),
        "eligible": bool(eligible),
        "outcome": "empty_output",
        "first_draft_text": "",
        "accepted_text": "",
        "accepted_exact": None,
        "error": "" if eligible else "no_eligible_parent",
        "candidate_traces": [],
        "llm_timings": [],
        "cost": {},
    }
    if not eligible:
        _write_json(path, payload)
        return payload
    bits = str(
        compress_payload(f"{frozen_payload(post_id)}:f{frame}", build_dictionary(post)).get("compressed")
        or ""
    )
    parent_idx, angle_idx, _pb, _ab = consume_quota_bits(bits, len(eligible), QUOTA)
    chosen = eligible[parent_idx]
    artifact, angles = conversational_parent_codebook(
        post, post_id=post_id, parent_id=chosen["parent_id"], quota=QUOTA
    )
    if not artifact.eligible or not angles:
        payload["error"] = artifact.ineligible_reason or "underfull_after_select"
        _write_json(path, payload)
        return payload
    if angle_idx >= len(angles):
        angle_idx %= len(angles)
    mutated = post_with_parent_codebook(
        post,
        parent_id=chosen["parent_id"],
        parent_body=chosen["body"],
        angles=angles,
    )
    timings: list[dict[str, Any]] = []
    try:
        g0g3.force_model_generation()
        augmentation, samples, _selected = g0g3.prepare_shared(
            pipeline, mutated, f"{frozen_payload(post_id)}:f{frame}"
        )
        selected = angles[angle_idx]
        augmentation = _force_parent_chain(augmentation, mutated["comments"][0])
        augmentation["angleEmbedding"]["selectedAngle"] = selected
        augmentation["angleEmbedding"]["TangentsDB"] = angles
        match = samples[0].get("best_match") if samples else ""
        samples = [{**selected, "best_match": match}]
        groups = pipeline.generate_candidate_groups(
            samples=samples,
            post_augmentation=augmentation,
            selected_angle=selected,
            prompt_style=G1.prompt_style,
            encode_run_id=uuid4().hex,
            llm_timings=timings,
        )
        attempt = g0g3.finish_arm(pipeline, G1, post_id, augmentation, selected, groups)
    except Exception as exc:
        payload["error"] = str(exc)
        payload["outcome"] = "generation_failure"
        payload["selected_parent_id"] = chosen["parent_id"]
        payload["codebook_hash"] = artifact.content_hash
        payload["llm_timings"] = timings if keep_traces else []
        payload["cost"] = _cost(timings)
        _write_json(path, payload)
        return payload
    dumped = attempt
    traces: list[dict[str, Any]] = []
    if keep_traces:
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
            "arm": "CONV8",
            "quota": QUOTA,
            "frame": frame,
            "codebook_kind": "conversational_sibling_replies",
            "codebook_hash": artifact.content_hash,
            "eligible": True,
            "n_codebook_angles": len(angles),
            "selected_parent_id": chosen["parent_id"],
            "selected_angle_idx": angle_idx,
            "eligible_parent_n": len(eligible),
            "parent_bits": payload["parent_bits"],
            "angle_bits": payload["angle_bits"],
            "recoverable_bits": payload["recoverable_bits"],
            "historical_parent_id": hist_id,
            "frames_for_32bit_payload": payload["frames_for_32bit_payload"],
            "candidate_traces": traces,
            "llm_timings": timings if keep_traces else [],
            "cost": _cost(timings),
        }
    )
    _write_json(path, dumped)
    return dumped


def run_generate(*, run_dir: Path, limit: int, frames: int, keep_traces: bool) -> dict[str, Any]:
    cells = j1_hit_cells()
    rows = j1_our_rows()
    post_ids = [post_id for post_id in development_post_ids(cells, limit=limit) if post_id in rows]
    run_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        run_dir / "manifest.json",
        {
            "created_at_utc": datetime.now(UTC).isoformat(),
            "limit": limit,
            "post_ids": post_ids,
            "quota": QUOTA,
            "frames": frames,
            "codebook_kind": "conversational_sibling_replies",
            "writing": "G1/natural",
            "note": "Sibling-reply distinctions frozen before payload bits. Not frozen LUCID.",
        },
    )
    os.environ["WORKFLOW_ENCODING_PROFILE"] = "balanced"
    os.environ["WORKFLOW_STEGO_GENERATION_MODE"] = "model"
    pipeline = StegoPipeline()
    attempts: list[dict[str, Any]] = []
    for post_id in post_ids:
        for frame in range(frames):
            row = _generate_frame(
                pipeline,
                run_dir=run_dir,
                post_id=post_id,
                row=rows[post_id],
                frame=frame,
                keep_traces=keep_traces,
            )
            attempts.append(row)
            _LOG.info(
                "conv_codebook_done post_id={} frame={} eligible={} outcome={}",
                post_id,
                frame,
                row.get("eligible"),
                row.get("outcome"),
            )
    frame0 = [row for row in attempts if int(row.get("frame") or 0) == 0]
    n = len(post_ids)
    summary = {
        "n_posts": n,
        "n_attempts": len(attempts),
        "frames": frames,
        "eligible_n": sum(1 for row in frame0 if row.get("eligible")),
        "emitted_n": sum(1 for row in frame0 if str(row.get("first_draft_text") or "").strip()),
        "exact_n": sum(1 for row in frame0 if row.get("accepted_exact") is True),
        "run_dir": str(run_dir),
    }
    (run_dir / "attempts.jsonl").write_text(dump_jsonl(attempts), encoding="utf-8")
    _write_json(run_dir / "summary.json", summary)
    return summary


def _j1_summary_from_judgments(judgments: list[dict[str, Any]]) -> dict[str, Any]:
    by_post: dict[str, list[dict[str, Any]]] = {}
    for row in judgments:
        by_post.setdefault(str(row.get("post_id")), []).append(row)
    bundle: dict[str, Any] = {}
    hits = errors = 0
    for post_id, rows in sorted(by_post.items()):
        post_hits = 0
        post_ok = 0
        for row in rows:
            if row.get("error"):
                errors += 1
                continue
            post_ok += 1
            inserted = int(row["answer"]["inserted_index"])
            hit = int(row.get("result", {}).get("inserted_index") == inserted)
            post_hits += hit
            hits += hit
        bundle[post_id] = {
            "n": post_ok,
            "any_hit": post_hits > 0,
            "all_hit": post_ok > 0 and post_hits == post_ok,
            "hits": post_hits,
        }
    n_bundle = len(bundle)
    return {
        "n_rows": len(judgments),
        "carrier_hits": hits,
        "errors": errors,
        "bundle_n": n_bundle,
        "bundle_any_detected": sum(1 for item in bundle.values() if item["any_hit"]),
        "bundle_all_detected": sum(1 for item in bundle.values() if item["all_hit"]),
        "by_post": bundle,
    }


def run_j1(run_dir: Path, limit: int, args: argparse.Namespace) -> int:
    j1_dir = run_dir / "j1"
    j1_dir.mkdir(parents=True, exist_ok=True)
    grouped = g0g3_j1.pairs_by_post(load_jsonl(g0g3_j1.J1_DATA / "paired_rows.jsonl"))
    post_dirs = sorted(path for path in (run_dir / "arms").iterdir() if path.is_dir())
    if limit > 0:
        post_dirs = post_dirs[:limit]
    tasks: list[dict[str, Any]] = []
    from services.judge_slate_service import build_standout, load_post_comments, standout_humans

    for post_dir in post_dirs:
        post_id = post_dir.name
        pair = grouped.get(post_id)
        if not pair or "our_method" not in pair:
            continue
        post, comments = load_post_comments(g0g3_j1.J1_DATASET, post_id)
        for arm_path in sorted(post_dir.glob("CONV8_f*.json")):
            row = json.loads(arm_path.read_text(encoding="utf-8"))
            text = str(row.get("accepted_text") or row.get("first_draft_text") or "").strip()
            if not text:
                continue
            fake = {
                "our_method": {
                    **pair["our_method"],
                    "stegotext": text,
                    "pair_id": f"{pair['our_method']['pair_id']}::{arm_path.stem}",
                },
                "zlg": pair.get("zlg") or pair["our_method"],
            }
            if len(standout_humans(fake, comments)) < 9:
                continue
            task = build_standout(fake, post, comments)[0].model_dump()
            task["arm"] = arm_path.stem
            task["pair_id"] = fake["our_method"]["pair_id"]
            task["frame"] = row.get("frame")
            tasks.append(task)

    class _Args:
        backend = args.backend
        model = None
        max_workers = args.max_workers
        dry_run = False

    if not tasks:
        _write_json(j1_dir / "j1_summary.json", {"n_tasks": 0, "note": "no carriers"})
        print(json.dumps({"n_tasks": 0, "j1": "skipped"}))
        return 0
    code = g0g3_j1._judge(j1_dir, tasks, _Args())  # type: ignore[arg-type]
    judgments = load_jsonl(j1_dir / "standout_judgments.jsonl")
    payload = _j1_summary_from_judgments(judgments)
    _write_json(j1_dir / "j1_summary.json", payload)
    print(json.dumps({"j1": {k: v for k, v in payload.items() if k != "by_post"}}))
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--frames", type=int, default=1, help="Carriers per post for equal-payload bundles")
    parser.add_argument("--j1-only", action="store_true")
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--keep-traces", action="store_true")
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--max-workers", type=int, default=2)
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()
    configure_api_logging(level=args.log_level, log_file=None, enable_file_log=False)
    run_dir = Path(args.run_dir)
    if not args.j1_only:
        summary = run_generate(
            run_dir=run_dir, limit=args.limit, frames=args.frames, keep_traces=args.keep_traces
        )
        print(json.dumps(summary, ensure_ascii=False))
        if args.generate_only:
            return 0
    return run_j1(run_dir, args.limit, args)


if __name__ == "__main__":
    raise SystemExit(main())
