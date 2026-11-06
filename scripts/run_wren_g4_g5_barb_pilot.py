#!/usr/bin/env python3
"""G4/G5 style-example arms and BARB diagnostic generation. Does not rerun G0-G3."""

from __future__ import annotations

import argparse
import json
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

from infrastructure.json_logging import configure_api_logging  # noqa: E402
from services.wren_experiment import dump_jsonl  # noqa: E402
from services.wren_g0_g3 import (  # noqa: E402
    WrenArmAttempt,
    diagnostic_arm_specs,
    development_post_ids,
    frozen_payload,
    j1_hit_cells,
    j1_our_rows,
    post_from_source_row,
    summarize_arms,
)
from workflows.utils.workflow_llm_prompts import stego_encode_prompts_for_style  # noqa: E402

import run_wren_g0_g3_pilot as g0g3  # noqa: E402

_LOG = logger.bind(component="WrenG4G5BarbPilot")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _generate_post(
    pipeline: Any, run_dir: Path, post_id: str, row: dict[str, Any]
) -> list[WrenArmAttempt]:
    post = post_from_source_row(row)
    payload = frozen_payload(post_id)
    augmentation, samples, selected = g0g3.prepare_shared(pipeline, post, payload)
    results: list[WrenArmAttempt] = []
    for spec in diagnostic_arm_specs():
        path = g0g3.arm_path(run_dir, post_id, spec.name)
        if path.exists():
            results.append(WrenArmAttempt.model_validate_json(path.read_text(encoding="utf-8")))
            continue
        attempt = g0g3.run_arm(
            pipeline, spec, post_id=post_id, augmentation=augmentation, samples=samples, selected=selected
        )
        dumped = attempt
        g0g3.write_json(path, dumped)
        results.append(WrenArmAttempt.model_validate(dumped))
        _LOG.info("wren_diag_arm_done post_id={} arm={} outcome={}", post_id, spec.name, dumped.get("outcome"))
    return results


def run_pilot(*, run_dir: Path, limit: int, dry_run: bool) -> dict[str, Any]:
    cells = j1_hit_cells()
    rows = j1_our_rows()
    post_ids = [post_id for post_id in development_post_ids(cells, limit=limit) if post_id in rows]
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "limit": limit,
        "post_ids": post_ids,
        "arms": [spec.model_dump() for spec in diagnostic_arm_specs()],
        "dry_run": dry_run,
        "note": "Does not rerun G0-G3. Style examples are frozen held-out human replies.",
    }
    _write_json(run_dir / "manifest.json", manifest)
    if dry_run:
        styles = {
            spec.name: {
                "prompt_style": spec.prompt_style,
                "system_sha_prefix": stego_encode_prompts_for_style(spec.prompt_style).system_template[:80],
            }
            for spec in diagnostic_arm_specs()
        }
        payload = {"dry_run": True, "n_posts": len(post_ids), "post_ids": post_ids, "arms": styles}
        _write_json(run_dir / "dry_run.json", payload)
        return payload
    os.environ["WORKFLOW_ENCODING_PROFILE"] = "balanced"
    os.environ["WORKFLOW_STEGO_GENERATION_MODE"] = "model"
    os.environ["WORKFLOW_ANGLES_GENERATION_MODE"] = "model"
    from workflows.pipelines.stego import StegoPipeline

    pipeline = StegoPipeline()
    attempts: list[WrenArmAttempt] = []
    for post_id in post_ids:
        _LOG.bind(trace_id=uuid4()).info("wren_diag_post_start post_id={}", post_id)
        attempts.extend(_generate_post(pipeline, run_dir, post_id, rows[post_id]))
    summary = {
        "n_posts": len(post_ids),
        "n_attempts": len(attempts),
        "by_arm": summarize_arms(attempts),
        "run_dir": str(run_dir),
    }
    (run_dir / "attempts.jsonl").write_text(
        dump_jsonl(item.model_dump(mode="json") for item in attempts), encoding="utf-8"
    )
    _write_json(run_dir / "summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    configure_api_logging()
    summary = run_pilot(run_dir=Path(args.run_dir), limit=args.limit, dry_run=args.dry_run)
    print(json.dumps(summary, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
