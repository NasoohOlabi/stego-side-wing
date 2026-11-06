#!/usr/bin/env python3
"""W3 bundle-level J1: any-hit / all-hit over equal-useful-payload comment sets.

Runs on conversational multi-frame carriers when present. Also records an
independence estimate from existing frozen-LUCID K8/K16/K32 single-carrier J1
(not a substitute for a measured bundle).
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
ANSWERS = _REPO_ROOT / "docs/reports/project-wren/answers"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _independence(rate: float | None, comments: float) -> float | None:
    if rate is None:
        return None
    n = max(1, int(math.ceil(comments)))
    return round(1.0 - (1.0 - rate) ** n, 4)


def existing_parent_codebook_estimate() -> dict[str, Any]:
    curves = json.loads((ANSWERS / "parent_quota_capacity_curves.json").read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for quota in ("8", "16", "32"):
        j1_path = (
            _REPO_ROOT
            / "metrics/experiments/wren/w3"
            / f"parent_codebook_k{quota}_20260919"
            / "j1"
            / "j1_summary.json"
        )
        if not j1_path.exists():
            continue
        summary = json.loads(j1_path.read_text(encoding="utf-8"))
        arm = (summary.get("by_arm") or {}).get(f"K{quota}") or {}
        n = int(arm.get("n") or 0) - int(arm.get("errors") or 0)
        hits = int(arm.get("hit") or 0)
        rate = hits / n if n else None
        comments = float((curves.get("by_quota") or {}).get(quota, {}).get("mean_comments_for_payload") or 0)
        out[f"K{quota}"] = {
            "single_carrier_j1": {"hits": hits, "n": n, "rate": round(rate, 4) if rate is not None else None},
            "mean_comments_for_32bit": comments,
            "independence_bundle_any_rate": _independence(rate, comments),
            "note": "Single-carrier J1 only; independence is an estimate, not a measured bundle.",
        }
    return out


def measured_from_run(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "j1" / "j1_summary.json"
    if not path.exists():
        return {"available": False, "run_dir": str(run_dir)}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        "available": True,
        "run_dir": str(run_dir),
        "n_rows": payload.get("n_rows"),
        "carrier_hits": payload.get("carrier_hits"),
        "bundle_n": payload.get("bundle_n"),
        "bundle_any_detected": payload.get("bundle_any_detected"),
        "bundle_all_detected": payload.get("bundle_all_detected"),
        "errors": payload.get("errors"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-dir",
        default=str(_REPO_ROOT / "metrics/experiments/wren/w3/conversational_k8_20260919"),
    )
    args = parser.parse_args()
    payload = {
        "measured_conversational_bundle": measured_from_run(Path(args.run_dir)),
        "existing_frozen_lucid_independence_estimate": existing_parent_codebook_estimate(),
    }
    _write_json(ANSWERS / "w3_bundle_j1_summary.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
