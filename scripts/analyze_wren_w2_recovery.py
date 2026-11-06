"""Offline W2 recovery proxy: angle-token overlap on original vs edited carriers."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.wren_parent_fit import lexical_overlap  # noqa: E402

J1 = ROOT / (
    "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
    "/comparison_dataset"
)
EDITS = ROOT / "docs/reports/project-wren/w2_edits.jsonl"
OUT = ROOT / "docs/reports/project-wren/w2_recovery_proxy.json"


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _angle_text(source: dict[str, Any]) -> str:
    angle = ((source.get("embedding") or {}).get("angleEmbedding") or {}).get("selectedAngle") or {}
    return " ".join(
        str(angle.get(key) or "")
        for key in ("tangent", "source_quote", "category")
    )


def _source(row: dict[str, Any]) -> dict[str, Any]:
    raw = json.loads(Path(str(row["source_output_file"])).read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else [raw]
    return next(item for item in items if item.get("stegoText") == row["stegotext"])


def main() -> int:
    by_post = {
        str(row["post_id"]): row
        for row in _load(J1 / "paired_rows.jsonl")
        if row.get("method") == "our_method"
    }
    rows = _load(EDITS)
    kept: dict[str, list[float]] = {
        "original": [],
        "opener_only": [],
        "structural": [],
        "length_only": [],
    }
    for row in rows:
        source_row = by_post.get(str(row["post_id"]))
        if source_row is None:
            continue
        angle = _angle_text(_source(source_row))
        for edit in row["edits"]:
            if not edit.get("feasible") and edit["treatment"] != "original":
                continue
            kept[edit["treatment"]].append(lexical_overlap(angle, edit["text"]))
    summary: dict[str, Any] = {
        key: {
            "n": len(values),
            "mean_overlap": (sum(values) / len(values)) if values else None,
        }
        for key, values in kept.items()
    }
    summary["note"] = (
        "Lexical overlap with the selected angle is a proxy, not exact receiver "
        "decode. Real DecodePipeline was not run on these post-hoc edits."
    )
    OUT.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
