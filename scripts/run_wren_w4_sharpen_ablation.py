#!/usr/bin/env python3
"""W4 randomized sharpening ablation vs existing draft-only G1.

Canary is paired (sharpen generated for the same posts as live G1). Screen uses a
seeded coin-flip so only assigned posts pay for extra generation; live G1 remains
the draft-only control and is not rerun.
"""

from __future__ import annotations

import argparse
import json
import os
import random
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
from services.wren_experiment import dump_jsonl  # noqa: E402
from services.wren_g0_g3 import (  # noqa: E402
    WrenArmSpec,
    accepted_text,
    arm_outcome,
    development_post_ids,
    first_draft_text,
    frozen_payload,
    j1_hit_cells,
    j1_our_rows,
    load_jsonl,
    post_from_source_row,
)
from workflows.pipelines.stego import StegoPipeline  # noqa: E402

_LOG = logger.bind(component="WrenSharpenAblation")
G1 = WrenArmSpec(name="G1", prompt_style="natural", payload_bearing=True, verify_receiver=True)
G1_ARMS = _REPO_ROOT / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms"
SEED = 20260919


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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


def _assigned(post_id: str, *, paired: bool) -> bool:
    if paired:
        return True
    rng = random.Random(f"{SEED}:{post_id}:sharpen")
    return rng.random() < 0.5


def _live_g1(post_id: str) -> dict[str, Any]:
    path = G1_ARMS / post_id / "G1.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _generate_sharpen(
    pipeline: StegoPipeline,
    *,
    run_dir: Path,
    post_id: str,
    row: dict[str, Any],
    keep_traces: bool,
) -> dict[str, Any]:
    path = run_dir / "arms" / post_id / "SHARPEN.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    post = post_from_source_row(row)
    timings: list[dict[str, Any]] = []
    encode_run_id = uuid4().hex
    try:
        g0g3.force_model_generation()
        augmentation, samples, selected = g0g3.prepare_shared(pipeline, post, frozen_payload(post_id))
        groups = pipeline.generate_candidate_groups(
            samples=samples,
            post_augmentation=augmentation,
            selected_angle=selected,
            prompt_style=G1.prompt_style,
            encode_run_id=encode_run_id,
            llm_timings=timings,
        )
        draft = first_draft_text(groups)
        tangents = (augmentation.get("angleEmbedding") or {}).get("TangentsDB") or []
        validation = pipeline.evaluate_candidate_groups(
            encoded_results=groups,
            tangents_db=tangents if isinstance(tangents, list) else [],
            selected_angle=selected,
            post_augmentation=augmentation,
        )
        exact = bool(validation.get("succeeded"))
        accepted = accepted_text(validation) if exact else ""
        source = "draft" if exact else "none"
        if not exact:
            sharpened = pipeline.sharpen_until_accepted(
                validation=validation,
                encoded_results=groups,
                tangents_db=tangents if isinstance(tangents, list) else [],
                selected_angle=selected,
                post_augmentation=augmentation,
                encode_run_id=encode_run_id,
                llm_timings=timings,
            )
            if sharpened is not None:
                accepted_candidate, sharpen_validation = sharpened
                exact = True
                accepted = str(accepted_candidate.get("text") or accepted_text(sharpen_validation) or "").strip()
                source = "context_sharpen"
        traces = []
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
                            "generation_mode": group.get("generation_mode") or "draft",
                        }
                    )
                    order += 1
        dumped = {
            "post_id": post_id,
            "arm": "SHARPEN",
            "prompt_style": "natural_sharpened",
            "payload_bearing": True,
            "first_draft_text": draft,
            "accepted_text": accepted,
            "first_draft_exact": bool(validation.get("succeeded")),
            "accepted_exact": exact,
            "outcome": arm_outcome(
                draft=draft, generation_error=None, verify=True, exact=exact if exact else False
            ),
            "acceptance_source": source,
            "selected_parent_id": g0g3.parent_id(augmentation),
            "selected_angle_idx": g0g3.angle_idx(augmentation),
            "error": "",
            "candidate_count": sum(len(group.get("texts") or []) for group in groups),
            "candidate_traces": traces,
            "llm_timings": timings if keep_traces else [],
            "cost": _cost(timings),
            "live_g1_exact": _live_g1(post_id).get("accepted_exact"),
            "live_g1_outcome": _live_g1(post_id).get("outcome"),
        }
    except Exception as exc:
        dumped = {
            "post_id": post_id,
            "arm": "SHARPEN",
            "prompt_style": "natural_sharpened",
            "outcome": "generation_failure",
            "error": str(exc),
            "first_draft_text": "",
            "accepted_text": "",
            "accepted_exact": None,
            "llm_timings": timings if keep_traces else [],
            "cost": _cost(timings),
        }
    _write_json(path, dumped)
    return dumped


def run_generate(*, run_dir: Path, limit: int, paired: bool, keep_traces: bool) -> dict[str, Any]:
    cells = j1_hit_cells()
    rows = j1_our_rows()
    post_ids = [post_id for post_id in development_post_ids(cells, limit=limit) if post_id in rows]
    assigned = [post_id for post_id in post_ids if _assigned(post_id, paired=paired)]
    run_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        run_dir / "manifest.json",
        {
            "created_at_utc": datetime.now(UTC).isoformat(),
            "limit": limit,
            "post_ids": post_ids,
            "assigned_post_ids": assigned,
            "paired": paired,
            "seed": SEED,
            "control": "existing G1 draft-only from g0_g3_live_20260919",
            "treatment": "natural drafts, then context-sharpen if receiver fails",
        },
    )
    os.environ["WORKFLOW_ENCODING_PROFILE"] = "balanced"
    os.environ["WORKFLOW_STEGO_GENERATION_MODE"] = "model"
    pipeline = StegoPipeline()
    attempts: list[dict[str, Any]] = []
    for post_id in assigned:
        row = _generate_sharpen(
            pipeline, run_dir=run_dir, post_id=post_id, row=rows[post_id], keep_traces=keep_traces
        )
        attempts.append(row)
        _LOG.info(
            "sharpen_done post_id={} source={} outcome={}",
            post_id,
            row.get("acceptance_source"),
            row.get("outcome"),
        )
    summary = {
        "n_posts_considered": len(post_ids),
        "n_assigned": len(assigned),
        "exact_n": sum(1 for row in attempts if row.get("accepted_exact") is True),
        "sharpen_accepted_n": sum(1 for row in attempts if row.get("acceptance_source") == "context_sharpen"),
        "draft_accepted_n": sum(1 for row in attempts if row.get("acceptance_source") == "draft"),
        "live_g1_exact_on_assigned": sum(
            1 for post_id in assigned if _live_g1(post_id).get("accepted_exact") is True
        ),
        "run_dir": str(run_dir),
    }
    (run_dir / "attempts.jsonl").write_text(dump_jsonl(attempts), encoding="utf-8")
    _write_json(run_dir / "summary.json", summary)
    return summary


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
        arm_path = post_dir / "SHARPEN.json"
        if not arm_path.exists():
            continue
        row = json.loads(arm_path.read_text(encoding="utf-8"))
        text = str(row.get("accepted_text") or row.get("first_draft_text") or "").strip()
        if not text:
            continue
        fake = {
            "our_method": {
                **pair["our_method"],
                "stegotext": text,
                "pair_id": f"{pair['our_method']['pair_id']}::SHARPEN",
            },
            "zlg": pair.get("zlg") or pair["our_method"],
        }
        if len(standout_humans(fake, comments)) < 9:
            continue
        task = build_standout(fake, post, comments)[0].model_dump()
        task["arm"] = "SHARPEN"
        task["pair_id"] = fake["our_method"]["pair_id"]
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
    hits = errors = 0
    for row in judgments:
        if row.get("error"):
            errors += 1
            continue
        inserted = int(row["answer"]["inserted_index"])
        hits += int(row.get("result", {}).get("inserted_index") == inserted)
    payload = {"n_rows": len(judgments), "hits": hits, "errors": errors}
    _write_json(j1_dir / "j1_summary.json", payload)
    print(json.dumps({"j1": payload}))
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--paired", action="store_true", help="Generate sharpen for every selected post")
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
            run_dir=run_dir, limit=args.limit, paired=args.paired, keep_traces=args.keep_traces
        )
        print(json.dumps(summary, ensure_ascii=False))
        if args.generate_only:
            return 0
    return run_j1(run_dir, args.limit, args)


if __name__ == "__main__":
    raise SystemExit(main())
