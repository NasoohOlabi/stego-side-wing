#!/usr/bin/env python3
"""Run the WREN G0-G3 writing factorial against frozen J1 development posts."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from loguru import logger

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from infrastructure.json_logging import configure_api_logging  # noqa: E402
from services.wren_experiment import dump_jsonl  # noqa: E402
from services.wren_g0_g3 import (  # noqa: E402
    J1_DATA,
    WrenArmAttempt,
    WrenArmSpec,
    accepted_text,
    arm_outcome,
    arm_specs,
    candidate_count,
    development_post_ids,
    first_draft_text,
    frozen_payload,
    j1_hit_cells,
    j1_our_rows,
    persist_wren_encode_to_config,
    post_from_source_row,
    summarize_arms,
)
from workflows.contracts import PostAugmentation  # noqa: E402
from workflows.pipelines.stego import StegoPipeline  # noqa: E402
from workflows.utils.workflow_llm_prompts import stego_encode_prompts_for_style  # noqa: E402

_LOG = logger.bind(component="WrenG0G3Pilot")
RUNS_ROOT = _REPO_ROOT / "metrics" / "experiments" / "wren" / "g0_g3"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _arm_path(run_dir: Path, post_id: str, arm: str) -> Path:
    return run_dir / "arms" / post_id / f"{arm}.json"


def _force_model_generation() -> None:
    os.environ["WORKFLOW_ENCODING_PROFILE"] = "balanced"
    os.environ["WORKFLOW_STEGO_GENERATION_MODE"] = "model"
    os.environ["WORKFLOW_ANGLES_GENERATION_MODE"] = "model"


def _parent_id(post_augmentation: Mapping[str, Any]) -> str | None:
    chain = (post_augmentation.get("commentEmbedding") or {}).get("pickedCommentChain") or []
    if not isinstance(chain, list) or not chain:
        return None
    last = chain[-1] if isinstance(chain[-1], dict) else {}
    return str(last.get("id") or last.get("name") or "") or None


def _angle_idx(post_augmentation: Mapping[str, Any]) -> int | None:
    selected = (post_augmentation.get("angleEmbedding") or {}).get("selectedAngle") or {}
    idx = selected.get("idx")
    return int(idx) if isinstance(idx, int) else None


def _prepare_shared(
    pipeline: StegoPipeline, post: dict[str, Any], payload: str
) -> tuple[PostAugmentation, list[dict[str, Any]], dict[str, Any]]:
    augmentation = pipeline.augment_post(payload, post)
    samples, _tangents = pipeline.build_samples(augmentation, post)
    selected = (augmentation.get("angleEmbedding") or {}).get("selectedAngle") or {}
    return augmentation, samples, selected if isinstance(selected, dict) else {}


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


def _traces_from_groups(
    groups: list[dict[str, Any]], evaluations: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    eval_by: dict[tuple[int, int], dict[str, Any]] = {}
    for item in evaluations or []:
        eval_by[(int(item.get("group_index") or 0), int(item.get("candidate_index") or 0))] = item
    traces: list[dict[str, Any]] = []
    order = 0
    for group_i, group in enumerate(groups):
        for cand_i, text in enumerate(group.get("texts") or []):
            row: dict[str, Any] = {
                "order": order,
                "group_index": group_i,
                "candidate_index": cand_i,
                "text": str(text or "").strip(),
            }
            ev = eval_by.get((group_i, cand_i))
            if ev:
                row["distance_bucket"] = ev.get("distance_bucket")
                row["accepted"] = bool(ev.get("accepted"))
                row["rejection_reasons"] = [str(item) for item in (ev.get("rejection_reasons") or [])]
                row["exact_decode"] = ev.get("distance_bucket") == "exact"
            traces.append(row)
            order += 1
    return traces


def _run_arm(
    pipeline: StegoPipeline,
    spec: WrenArmSpec,
    *,
    post_id: str,
    augmentation: PostAugmentation,
    samples: list[dict[str, Any]],
    selected: dict[str, Any],
    keep_traces: bool = False,
) -> dict[str, Any]:
    timings: list[dict[str, Any]] = []
    try:
        groups = pipeline.generate_candidate_groups(
            samples=samples,
            post_augmentation=augmentation,
            selected_angle=selected,
            prompt_style=spec.prompt_style,
            encode_run_id=uuid4().hex,
            llm_timings=timings,
        )
    except Exception as exc:
        attempt = WrenArmAttempt(
            post_id=post_id,
            arm=spec.name,
            prompt_style=spec.prompt_style,
            payload_bearing=spec.payload_bearing,
            outcome=arm_outcome(draft="", generation_error=str(exc), verify=False, exact=None),
            error=str(exc),
            selected_parent_id=_parent_id(augmentation),
            selected_angle_idx=_angle_idx(augmentation),
        )
        dumped = attempt.model_dump(mode="json")
        if keep_traces:
            dumped.update({"candidate_traces": [], "llm_timings": timings, "cost": _cost(timings)})
        return dumped
    return _finish_arm(
        pipeline, spec, post_id, augmentation, selected, groups, timings=timings, keep_traces=keep_traces
    )


def _finish_arm(
    pipeline: StegoPipeline,
    spec: WrenArmSpec,
    post_id: str,
    augmentation: PostAugmentation,
    selected: dict[str, Any],
    groups: list[dict[str, Any]],
    timings: list[dict[str, Any]] | None = None,
    keep_traces: bool = False,
) -> dict[str, Any]:
    timings = timings or []
    draft = first_draft_text(groups)
    exact: bool | None = None
    accepted = draft if not spec.verify_receiver else ""
    evaluations: list[dict[str, Any]] = []
    if spec.verify_receiver and groups:
        tangents = (augmentation.get("angleEmbedding") or {}).get("TangentsDB") or []
        validation = pipeline.evaluate_candidate_groups(
            encoded_results=groups,
            tangents_db=tangents if isinstance(tangents, list) else [],
            selected_angle=selected,
            post_augmentation=augmentation,
        )
        exact = bool(validation.get("succeeded"))
        accepted = accepted_text(validation) if exact else ""
        details = validation.get("validationDetails") or {}
        candidate_details = details.get("candidates") if isinstance(details, dict) else None
        evaluations = candidate_details if isinstance(candidate_details, list) else []
    attempt = WrenArmAttempt(
        post_id=post_id,
        arm=spec.name,
        prompt_style=spec.prompt_style,
        payload_bearing=spec.payload_bearing,
        first_draft_text=draft,
        accepted_text=accepted,
        first_draft_exact=exact,
        accepted_exact=exact if spec.verify_receiver else None,
        outcome=arm_outcome(
            draft=draft, generation_error=None, verify=spec.verify_receiver, exact=exact
        ),
        selected_parent_id=_parent_id(augmentation),
        selected_angle_idx=_angle_idx(augmentation),
        candidate_count=candidate_count(groups),
    )
    dumped = attempt.model_dump(mode="json")
    if keep_traces:
        dumped.update(
            {
                "candidate_traces": _traces_from_groups(groups, evaluations),
                "llm_timings": timings,
                "cost": _cost(timings),
            }
        )
    return dumped


def _dry_run_payload(post_ids: list[str], rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    missing = [post_id for post_id in post_ids if post_id not in rows]
    styles = {
        spec.name: {
            "prompt_style": spec.prompt_style,
            "system_sha_prefix": stego_encode_prompts_for_style(spec.prompt_style).system_template[:80],
        }
        for spec in arm_specs()
    }
    return {
        "dry_run": True,
        "n_posts": len(post_ids),
        "post_ids": post_ids,
        "missing_source_rows": missing,
        "arms": styles,
    }


def _attempt_dump(row: WrenArmAttempt | dict[str, Any]) -> dict[str, Any]:
    if isinstance(row, WrenArmAttempt):
        return row.model_dump(mode="json")
    return dict(row)


def _attempt_model(row: WrenArmAttempt | dict[str, Any]) -> WrenArmAttempt:
    return row if isinstance(row, WrenArmAttempt) else WrenArmAttempt.model_validate(row)


def _trace_coverage(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    n_arms = len(attempts)
    with_traces = [row for row in attempts if row.get("candidate_traces")]
    n_texts = 0
    n_rejected = 0
    n_accepted_in_pool = 0
    for row in with_traces:
        accepted = str(row.get("accepted_text") or "").strip()
        for item in row.get("candidate_traces") or []:
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            n_texts += 1
            if accepted and text == accepted:
                n_accepted_in_pool += 1
            else:
                n_rejected += 1
    costs = [row.get("cost") or {} for row in attempts if row.get("cost")]
    return {
        "n_arms": n_arms,
        "n_arms_with_traces": len(with_traces),
        "n_candidate_texts": n_texts,
        "n_rejected_texts": n_rejected,
        "n_accepted_texts_in_pool": n_accepted_in_pool,
        "n_with_costs": len(costs),
        "prompt_tokens_sum": sum(int(item.get("prompt_tokens_sum") or 0) for item in costs),
        "completion_tokens_sum": sum(int(item.get("completion_tokens_sum") or 0) for item in costs),
        "llm_wall_ms_sum": sum(int(item.get("llm_wall_ms_sum") or 0) for item in costs),
        "llm_calls": sum(int(item.get("llm_calls") or 0) for item in costs),
    }


def _pool_policies_for_arm(attempts: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    from services.wren_acceptance import WrenDraftTrace, select_by_policy

    policies = (
        "first_draft",
        "seeded_random_draft",
        "all_exact_decodable",
        "existing_selected",
        "seeded_random_accepted",
    )
    counts = {policy: {"n": 0, "exact_n": 0} for policy in policies}
    n_with_eval = 0
    for row in attempts:
        if row.get("arm") != arm:
            continue
        traces = row.get("candidate_traces") or []
        if not traces:
            continue
        accepted = str(row.get("accepted_text") or "").strip()
        drafts: list[WrenDraftTrace] = []
        for item in traces:
            text = str(item.get("text") or "").strip()
            exact = item.get("exact_decode")
            if exact is None:
                exact = item.get("distance_bucket") == "exact"
            drafts.append(
                WrenDraftTrace(
                    order=int(item.get("order") or 0),
                    group_index=int(item.get("group_index") or 0),
                    candidate_index=int(item.get("candidate_index") or 0),
                    text=text,
                    exact_decode=bool(exact),
                    accepted=bool(accepted) and text == accepted,
                    rejection_reasons=[str(reason) for reason in (item.get("rejection_reasons") or [])],
                )
            )
        if any(item.exact_decode is not None for item in drafts):
            n_with_eval += 1
        for policy in policies:
            chosen = select_by_policy(drafts, policy, seed=20260919)
            counts[policy]["n"] += 1
            counts[policy]["exact_n"] += int(bool(chosen and chosen.exact_decode))
    rates = {
        policy: {**bucket, "exact_rate": round(bucket["exact_n"] / bucket["n"], 4) if bucket["n"] else None}
        for policy, bucket in counts.items()
    }
    return {"n_posts_with_traces": counts["first_draft"]["n"], "n_with_decode_eval": n_with_eval, "by_policy": rates}


def run_pilot(
    *,
    run_dir: Path,
    limit: int,
    dry_run: bool,
    persist_prompts: bool,
    keep_traces: bool = False,
) -> dict[str, Any]:
    if persist_prompts:
        persist_wren_encode_to_config()
    cells = j1_hit_cells()
    rows = j1_our_rows()
    post_ids = [post_id for post_id in development_post_ids(cells, limit=limit) if post_id in rows]
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "j1_data": str(J1_DATA),
        "limit": limit,
        "post_ids": post_ids,
        "arms": [spec.model_dump() for spec in arm_specs()],
        "dry_run": dry_run,
        "keep_traces": keep_traces,
        "note": (
            "Traced G0-G3 rerun. Not the original g0_g3_live_20260919 files. "
            "Stores candidate_traces, rejection, and costs when keep_traces is true."
        ),
    }
    _write_json(run_dir / "manifest.json", manifest)
    if dry_run:
        payload = _dry_run_payload(post_ids, rows)
        _write_json(run_dir / "dry_run.json", payload)
        return payload
    return _generate_all(run_dir, post_ids, rows, keep_traces=keep_traces)


def _generate_all(
    run_dir: Path,
    post_ids: list[str],
    rows: dict[str, dict[str, Any]],
    keep_traces: bool = False,
) -> dict[str, Any]:
    _force_model_generation()
    pipeline = StegoPipeline()
    attempts: list[dict[str, Any]] = []
    for post_id in post_ids:
        _LOG.bind(trace_id=uuid4()).info("wren_g0_g3_post_start post_id={}", post_id)
        attempts.extend(_generate_post(pipeline, run_dir, post_id, rows[post_id], keep_traces=keep_traces))
    models = [_attempt_model(row) for row in attempts]
    original = {
        "G1_exact": 24,
        "G3_exact": 29,
        "G1_emitted": 46,
        "G3_emitted": 46,
        "source": "g0_g3_live_20260919",
    }
    by_arm = summarize_arms(models)
    summary: dict[str, Any] = {
        "n_posts": len(post_ids),
        "n_attempts": len(attempts),
        "by_arm": by_arm,
        "vs_original_live": {
            "G1_exact": {
                "traced": by_arm.get("G1", {}).get("exact_recovery_n"),
                "original": original["G1_exact"],
            },
            "G3_exact": {
                "traced": by_arm.get("G3", {}).get("exact_recovery_n"),
                "original": original["G3_exact"],
            },
        },
        "run_dir": str(run_dir),
        "keep_traces": keep_traces,
        "note": "Traced rerun. Not g0_g3_live_20260919.",
    }
    if keep_traces:
        summary["trace_coverage"] = _trace_coverage(attempts)
        summary["w4_pool_G1"] = _pool_policies_for_arm(attempts, "G1")
        summary["w4_pool_G3"] = _pool_policies_for_arm(attempts, "G3")
    (run_dir / "attempts.jsonl").write_text(dump_jsonl(attempts), encoding="utf-8")
    _write_json(run_dir / "summary.json", summary)
    return summary


def _generate_post(
    pipeline: StegoPipeline,
    run_dir: Path,
    post_id: str,
    row: dict[str, Any],
    keep_traces: bool = False,
) -> list[dict[str, Any]]:
    post = post_from_source_row(row)
    payload = frozen_payload(post_id)
    augmentation, samples, selected = _prepare_shared(pipeline, post, payload)
    results: list[dict[str, Any]] = []
    for spec in arm_specs():
        path = _arm_path(run_dir, post_id, spec.name)
        if path.exists():
            results.append(json.loads(path.read_text(encoding="utf-8")))
            continue
        dumped = _run_arm(
            pipeline,
            spec,
            post_id=post_id,
            augmentation=augmentation,
            samples=samples,
            selected=selected,
            keep_traces=keep_traces,
        )
        dumped = _attempt_dump(dumped)
        _write_json(path, dumped)
        results.append(dumped)
        _LOG.info("wren_g0_g3_arm_done post_id={} arm={} outcome={}", post_id, spec.name, dumped.get("outcome"))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-persist-prompts", action="store_true")
    parser.add_argument("--keep-traces", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()
    configure_api_logging(level=args.log_level, log_file=None, enable_file_log=False)
    run_dir = args.run_dir or (
        RUNS_ROOT / f"g0_g3_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"
    )
    summary = run_pilot(
        run_dir=run_dir.resolve(),
        limit=args.limit,
        dry_run=bool(args.dry_run),
        persist_prompts=not args.skip_persist_prompts,
        keep_traces=bool(args.keep_traces),
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


# Public experiment interfaces; retain legacy helper names for compatibility.
force_model_generation = _force_model_generation
prepare_shared = _prepare_shared
finish_arm = _finish_arm
arm_path = _arm_path
run_arm = _run_arm
write_json = _write_json
parent_id = _parent_id
angle_idx = _angle_idx


if __name__ == "__main__":
    raise SystemExit(main())
