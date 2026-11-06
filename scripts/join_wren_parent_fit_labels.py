"""Join blinded parent-fit labels with the sealed J1 key after annotation."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.wren_experiment import dump_jsonl  # noqa: E402

DEFAULT = ROOT / "docs/reports/project-wren/parent_fit_audit"


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _rate(rows: list[dict[str, Any]], field: str) -> dict[str, Any]:
    values = [bool(row.get(field)) for row in rows if row.get(field) is not None]
    return {"n": len(values), "true": sum(values), "rate": (sum(values) / len(values)) if values else None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-dir", default=str(DEFAULT))
    args = parser.parse_args()
    directory = Path(args.audit_dir)
    labels = {str(row["audit_id"]): row for row in _load(directory / "labels.jsonl")}
    sealed = _load(directory / "sealed_key.jsonl")
    joined: list[dict[str, Any]] = []
    for key in sealed:
        label = labels.get(str(key["audit_id"]))
        if label is None:
            continue
        joined.append({**key, **{k: v for k, v in label.items() if k != "audit_id"}})
    (directory / "joined.jsonl").write_text(dump_jsonl(joined), encoding="utf-8")
    by_hit = {
        "detected": [row for row in joined if row.get("j1_detected") is True],
        "missed": [row for row in joined if row.get("j1_detected") is False],
    }
    summary = {
        "n_joined": len(joined),
        "annotator_counts": dict(Counter(str(row.get("annotator_id")) for row in joined)),
        "overall": {
            "post_relevant": _rate(joined, "post_relevant"),
            "parent_relevant": _rate(joined, "parent_relevant"),
            "ordinary_reply_expressible": _rate(joined, "ordinary_reply_expressible"),
        },
        "by_j1": {
            name: {
                "parent_relevant": _rate(rows, "parent_relevant"),
                "ordinary_reply_expressible": _rate(rows, "ordinary_reply_expressible"),
            }
            for name, rows in by_hit.items()
        },
        "note": "Lexical overlap is not a relevance label. These are blinded construct labels.",
    }
    (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
