#!/usr/bin/env python3
"""W3 parent-specific codebook generation (G1 writing) then J1 on successful carriers."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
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
    lucid_candidates_from_raw,
    parent_specific_codebook,
    post_with_parent_codebook,
    recover_parent_body,
    selected_parent_from_chain,
)
from workflows.contracts import PostAugmentation  # noqa: E402
from workflows.pipelines.stego import StegoPipeline  # noqa: E402
from workflows.utils.lucid_tangent_db import post_context_text  # noqa: E402
from workflows.utils.stego_codec import build_dictionary, compress_payload  # noqa: E402
from workflows.utils.text_utils import flatten_comments  # noqa: E402

_LOG = logger.bind(component="WrenParentCodebookPilot")
G1 = WrenArmSpec(name="G1", prompt_style="natural", payload_bearing=True, verify_receiver=True)
G1_ARMS = _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms"
Quota = Literal[8, 16, 32]


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _candidates(item: dict[str, Any]) -> list[Any]:
    post = item.get("post") if isinstance(item.get("post"), dict) else {}
    report = post.get("lucid_tangents_db_report") if isinstance(post, dict) else None
    if isinstance(report, dict):
        return lucid_candidates_from_raw(list(report.get("candidates") or []))
    return []


def _historical_parent(post_id: str, row: dict[str, Any], post: dict[str, Any]) -> tuple[str, str]:
    g1_path = G1_ARMS / post_id / "G1.json"
    parent_id = ""
    if g1_path.exists():
        parent_id = str(json.loads(g1_path.read_text(encoding="utf-8")).get("selected_parent_id") or "")
    item = source_item(row)
    chain = ((item.get("embedding") or {}).get("commentEmbedding") or {}).get("pickedCommentChain")
    source_id, source_body = selected_parent_from_chain(chain)
    parent_id = parent_id or (source_id or "")
    body, _reason = recover_parent_body(post, parent_id or None, source_body)
    return parent_id or "frozen-parent", " ".join(str(body or "").split())


def _force_parent_chain(augmentation: PostAugmentation, parent: dict[str, Any]) -> PostAugmentation:
    copied: PostAugmentation = json.loads(json.dumps(augmentation))
    comment = copied.setdefault("commentEmbedding", {})
    comment["pickedCommentChain"] = [parent]
    comment["targetType"] = "comment"
    return copied


def _arm_path(run_dir: Path, post_id: str, quota: int) -> Path:
    return run_dir / "arms" / post_id / f"K{quota}.json"


def _eligible_parents(
    *,
    run_dir: Path,
    post_id: str,
    post: dict[str, Any],
    candidates: list[Any],
    quota: Quota,
) -> list[dict[str, str]]:
    cache = run_dir / "eligibility" / f"{post_id}_K{quota}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    context = post_context_text(post)
    records: list[dict[str, str]] = []
    for comment in flatten_comments(post.get("comments")):
        parent_id = str(comment.get("id") or comment.get("name") or "")
        body = " ".join(str(comment.get("body") or "").split())
        if not parent_id or not body:
            continue
        artifact, _angles = parent_specific_codebook(
            post_id, parent_id, body, context, candidates, quota
        )
        if artifact.eligible:
            records.append(
                {"parent_id": parent_id, "body": body, "content_hash": artifact.content_hash}
            )
    records.sort(key=lambda item: item["parent_id"])
    _write_json(cache, records)
    return records


def _generate_one(
    pipeline: StegoPipeline,
    *,
    run_dir: Path,
    post_id: str,
    row: dict[str, Any],
    quota: Quota,
) -> dict[str, Any]:
    path = _arm_path(run_dir, post_id, quota)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    post = post_from_source_row(row)
    item = source_item(row)
    candidates = _candidates(item)
    hist_id, hist_body = _historical_parent(post_id, row, post)
    hist_artifact, _hist_angles = parent_specific_codebook(
        post_id, hist_id, hist_body, post_context_text(post), candidates, quota
    )
    eligible = _eligible_parents(
        run_dir=run_dir, post_id=post_id, post=post, candidates=candidates, quota=quota
    )
    payload: dict[str, Any] = {
        "post_id": post_id,
        "arm": f"K{quota}",
        "quota": quota,
        "prompt_style": "natural",
        "payload_bearing": True,
        "historical_parent_id": hist_id,
        "historical_parent_eligible": hist_artifact.eligible,
        "eligible_parent_n": len(eligible),
        "parent_bits": floor_log2(len(eligible)),
        "angle_bits": floor_log2(quota),
        "recoverable_bits": floor_log2(len(eligible)) + floor_log2(quota),
        "selected_parent_id": "",
        "codebook_hash": "",
        "eligible": bool(eligible),
        "ineligible_reason": "" if eligible else "no_eligible_parent",
        "n_codebook_angles": 0,
        "outcome": "empty_output",
        "first_draft_text": "",
        "accepted_text": "",
        "accepted_exact": None,
        "error": "" if eligible else "no_eligible_parent",
    }
    if not eligible:
        _write_json(path, payload)
        return payload
    bits = str(
        compress_payload(frozen_payload(post_id), build_dictionary(post)).get("compressed") or ""
    )
    parent_idx, angle_idx, _pb, _ab = consume_quota_bits(bits, len(eligible), quota)
    chosen = eligible[parent_idx]
    artifact, angles = parent_specific_codebook(
        post_id,
        chosen["parent_id"],
        chosen["body"],
        post_context_text(post),
        candidates,
        quota,
    )
    if not artifact.eligible or not angles:
        payload["error"] = artifact.ineligible_reason or "underfull_after_select"
        payload["ineligible_reason"] = payload["error"]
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
    try:
        g0g3.force_model_generation()
        augmentation, samples, selected = g0g3.prepare_shared(
            pipeline, mutated, frozen_payload(post_id)
        )
        selected = angles[angle_idx]
        augmentation = _force_parent_chain(augmentation, mutated["comments"][0])
        augmentation["angleEmbedding"]["selectedAngle"] = selected
        augmentation["angleEmbedding"]["TangentsDB"] = angles
        match = samples[0].get("best_match") if samples else ""
        samples = [{**selected, "best_match": match}]
        attempt = g0g3.run_arm(
            pipeline,
            G1,
            post_id=post_id,
            augmentation=augmentation,
            samples=samples,
            selected=selected,
        )
    except Exception as exc:
        payload["error"] = str(exc)
        payload["outcome"] = "generation_failure"
        payload["selected_parent_id"] = chosen["parent_id"]
        payload["codebook_hash"] = artifact.content_hash
        _write_json(path, payload)
        return payload
    dumped = attempt
    dumped.update(
        {
            "arm": f"K{quota}",
            "quota": quota,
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
            "historical_parent_eligible": hist_artifact.eligible,
        }
    )
    _write_json(path, dumped)
    return dumped


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_quota: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_quota.setdefault(str(row.get("quota")), []).append(row)
    out: dict[str, Any] = {}
    for quota, items in sorted(by_quota.items()):
        n = len(items)
        eligible = sum(1 for row in items if row.get("eligible"))
        exact = sum(1 for row in items if row.get("accepted_exact") is True)
        emitted = sum(1 for row in items if str(row.get("first_draft_text") or "").strip())
        out[quota] = {
            "n": n,
            "eligible_n": eligible,
            "emitted_n": emitted,
            "exact_n": exact,
            "exact_rate": round(exact / n, 4) if n else None,
            "ineligible_n": n - eligible,
        }
    return out


def run_generate(*, run_dir: Path, limit: int, quotas: list[int]) -> dict[str, Any]:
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
            "quotas": quotas,
            "writing": "G1/natural",
            "note": (
                "Eligible parents (those that fill K from the frozen LUCID pool) are "
                "listed before payload bits. Parent and angle indices use "
                "floor(log2(C))+floor(log2(K)). Historical parent is recorded, not forced."
            ),
        },
    )
    os.environ["WORKFLOW_ENCODING_PROFILE"] = "balanced"
    os.environ["WORKFLOW_STEGO_GENERATION_MODE"] = "model"
    pipeline = StegoPipeline()
    attempts: list[dict[str, Any]] = []
    for post_id in post_ids:
        for quota in quotas:
            row = _generate_one(
                pipeline, run_dir=run_dir, post_id=post_id, row=rows[post_id], quota=quota  # type: ignore[arg-type]
            )
            attempts.append(row)
            _LOG.info(
                "parent_codebook_done post_id={} K={} eligible={} outcome={}",
                post_id,
                quota,
                row.get("eligible"),
                row.get("outcome"),
            )
    summary = {
        "n_posts": len(post_ids),
        "n_attempts": len(attempts),
        "by_quota": _summarize(attempts),
        "run_dir": str(run_dir),
    }
    (run_dir / "attempts.jsonl").write_text(dump_jsonl(attempts), encoding="utf-8")
    _write_json(run_dir / "summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--quotas", default="8", help="Comma-separated K values from 8,16,32")
    parser.add_argument("--j1-only", action="store_true")
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--backend", choices=("claude", "codex"), default="codex")
    parser.add_argument("--max-workers", type=int, default=2)
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()
    configure_api_logging(level=args.log_level, log_file=None, enable_file_log=False)
    run_dir = Path(args.run_dir)
    quotas = [int(part) for part in str(args.quotas).split(",") if part.strip()]
    if any(q not in (8, 16, 32) for q in quotas):
        raise SystemExit("quotas must be 8, 16, and/or 32")
    if not args.j1_only:
        summary = run_generate(run_dir=run_dir, limit=args.limit, quotas=quotas)
        print(json.dumps(summary, ensure_ascii=False))
        if args.generate_only:
            return 0
    j1_dir = run_dir / "j1"
    code = _j1_k_files(run_dir / "arms", j1_dir, args)
    judgments = load_jsonl(j1_dir / "standout_judgments.jsonl")
    if judgments:
        from collections import defaultdict

        by: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "hit": 0, "errors": 0})
        for row in judgments:
            arm = str(row.get("arm") or "?")
            by[arm]["n"] += 1
            if row.get("error"):
                by[arm]["errors"] += 1
                continue
            inserted = int(row["answer"]["inserted_index"])
            by[arm]["hit"] += int(row.get("result", {}).get("inserted_index") == inserted)
        payload = {
            arm: {
                **bucket,
                "rate": round(bucket["hit"] / (bucket["n"] - bucket["errors"]), 4)
                if bucket["n"] > bucket["errors"]
                else None,
            }
            for arm, bucket in sorted(by.items())
        }
        _write_json(j1_dir / "j1_summary.json", {"n_rows": len(judgments), "by_arm": payload})
        print(json.dumps({"j1": payload}))
    return code


def _j1_k_files(arms_dir: Path, j1_dir: Path, args: argparse.Namespace) -> int:
    grouped = g0g3_j1.pairs_by_post(load_jsonl(g0g3_j1.J1_DATA / "paired_rows.jsonl"))
    post_dirs = sorted(path for path in arms_dir.iterdir() if path.is_dir())
    if args.limit > 0:
        post_dirs = post_dirs[: args.limit]
    tasks: list[dict[str, Any]] = []
    from services.judge_slate_service import build_standout, load_post_comments, standout_humans

    for post_dir in post_dirs:
        post_id = post_dir.name
        pair = grouped.get(post_id)
        if not pair or "our_method" not in pair:
            continue
        post, comments = load_post_comments(g0g3_j1.J1_DATASET, post_id)
        for arm_path in sorted(post_dir.glob("K*.json")):
            row = json.loads(arm_path.read_text(encoding="utf-8"))
            text = str(row.get("accepted_text") or row.get("first_draft_text") or "").strip()
            if not text:
                continue
            arm = str(row.get("arm") or arm_path.stem)
            fake = {
                "our_method": {
                    **pair["our_method"],
                    "stegotext": text,
                    "pair_id": f"{pair['our_method']['pair_id']}::{arm}",
                },
                "zlg": pair.get("zlg") or pair["our_method"],
            }
            if len(standout_humans(fake, comments)) < 9:
                continue
            task = build_standout(fake, post, comments)[0].model_dump()
            task["arm"] = arm
            task["pair_id"] = fake["our_method"]["pair_id"]
            tasks.append(task)
    class _Args:
        backend = args.backend
        model = None
        max_workers = args.max_workers
        dry_run = False

    j1_dir.mkdir(parents=True, exist_ok=True)
    if not tasks:
        _write_json(j1_dir / "j1_summary.json", {"n_tasks": 0, "note": "no successful carriers"})
        print(json.dumps({"n_tasks": 0, "j1": "skipped"}))
        return 0
    return g0g3_j1._judge(j1_dir, tasks, _Args())  # type: ignore[arg-type]


if __name__ == "__main__":
    raise SystemExit(main())
