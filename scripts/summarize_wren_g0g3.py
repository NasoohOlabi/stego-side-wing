"""Summarize G0-G3 generated drafts: errors, openers, and payload markers."""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.wren_writing import has_broad_conclusion, has_emotional_opening  # noqa: E402

DEFAULT = ROOT / "metrics/experiments/wren/g0g3_pilot_48/attempts.jsonl"


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_arm: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_arm[str(row["arm"])].append(row)
    summary = {}
    for arm, items in sorted(by_arm.items()):
        texts = [text for item in items for text in (item.get("generated") or [])]
        errors = sum(bool(item.get("error")) for item in items)
        nonempty = sum(bool(item.get("generated")) for item in items)
        summary[arm] = {
            "attempts": len(items),
            "errors": errors,
            "nonempty_attempts": nonempty,
            "drafts": len(texts),
            "emotional_opening_rate": (
                sum(has_emotional_opening(text) for text in texts) / len(texts) if texts else None
            ),
            "broad_conclusion_rate": (
                sum(has_broad_conclusion(text) for text in texts) / len(texts) if texts else None
            ),
            "honestly_rate": (
                sum(text.lower().lstrip().startswith("honestly") for text in texts) / len(texts)
                if texts
                else None
            ),
        }
    out = path.parent / "summary.json"
    payload = {"n_rows": len(rows), "arms": summary, "error_examples": Counter(
        str(item.get("error") or "")[:80] for item in rows if item.get("error")
    )}
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
