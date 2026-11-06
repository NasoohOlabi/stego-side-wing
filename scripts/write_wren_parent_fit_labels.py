"""Blind parent-fit labels for the 80-pair WREN-3 packet (annotator a1)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/reports/project-wren/parent_fit_audit/labels.jsonl"

# post_relevant, parent_relevant, ordinary_reply_expressible
# Judged from annotator cards only; sealed J1 key was not consulted while labeling.
LABELS: dict[str, tuple[bool, bool, bool]] = {
    "wren3-1n7vgtl": (True, False, False),
    "wren3-1lxjls6": (True, True, False),
    "wren3-1mg1x0u": (True, True, True),
    "wren3-1m0l9lz": (True, False, False),
    "wren3-1mffxft": (False, False, False),
    "wren3-1ml2lhd": (True, True, False),
    "wren3-1mxc4ma": (True, True, True),
    "wren3-1m964jv": (True, True, True),
    "wren3-1lrjlzj": (True, False, False),
    "wren3-1ltwhle": (False, False, False),
    "wren3-1mmjnsv": (True, False, False),
    "wren3-1lxidh4": (True, True, True),
    "wren3-1mw0nrd": (True, True, False),
    "wren3-1lpzfrb": (False, False, False),
    "wren3-1mcssm8": (True, True, True),
    "wren3-1lqigzt": (False, False, False),
    "wren3-1mk1orc": (True, False, False),
    "wren3-1lootoa": (False, False, False),
    "wren3-1lqu69t": (True, False, False),
    "wren3-1mq4hx5": (True, False, False),
    "wren3-1n8153f": (True, False, False),
    "wren3-1mhqzuk": (True, False, False),
    "wren3-1n2nrn6": (True, True, True),
    "wren3-1lr7tc1": (True, False, False),
    "wren3-1mk3kkx": (True, True, True),
    "wren3-1n46l1j": (True, True, False),
    "wren3-1n951gd": (True, True, True),
    "wren3-1m3gsf7": (True, True, True),
    "wren3-1m29seb": (True, True, True),
    "wren3-1mnnv15": (True, False, False),
    "wren3-1myf4ym": (True, True, True),
    "wren3-1lvkuqq": (False, False, False),
    "wren3-1mtudu9": (False, False, False),
    "wren3-1mylsi1": (False, False, False),
    "wren3-1lsjy5t": (True, False, False),
    "wren3-1lqp4kb": (True, False, False),
    "wren3-1mvh628": (True, True, True),
    "wren3-1m00vva": (True, True, False),
    "wren3-1n2dj6h": (True, True, True),
    "wren3-1ly9wws": (True, True, False),
    "wren3-1lt5vph": (True, False, False),
    "wren3-1mtunw2": (True, False, False),
    "wren3-1mk37uu": (True, True, False),
    "wren3-1m9dtuv": (True, False, False),
    "wren3-1lp23nz": (True, False, False),
    "wren3-1mpltgc": (False, False, False),
    "wren3-1n6j9sp": (True, False, False),
    "wren3-1n3j7a4": (True, False, False),
    "wren3-1n0mvi2": (False, False, False),
    "wren3-1muhnxa": (True, False, False),
    "wren3-1n6qd7d": (True, True, False),
    "wren3-1m7fagv": (True, False, False),
    "wren3-1lumwob": (True, False, False),
    "wren3-1lsnsb8": (False, False, False),
    "wren3-1n3dmol": (False, False, False),
    "wren3-1m2n7b7": (True, False, False),
    "wren3-1lqdcha": (True, False, False),
    "wren3-1mq83je": (False, False, False),
    "wren3-1n0ilg0": (True, False, False),
    "wren3-1n16htn": (True, False, True),
    "wren3-1n2y51r": (True, False, False),
    "wren3-1mmersm": (True, True, True),
    "wren3-1mjz67e": (False, False, False),
    "wren3-1lywaxb": (True, False, False),
    "wren3-1mr0g5z": (True, False, False),
    "wren3-1lqnb99": (True, False, False),
    "wren3-1n28q32": (True, True, False),
    "wren3-1mtzg07": (False, False, False),
    "wren3-1m7n2cs": (True, True, True),
    "wren3-1n940lx": (True, False, False),
    "wren3-1mwq193": (True, False, True),
    "wren3-1ml3ouz": (True, True, False),
    "wren3-1lqc72m": (True, False, False),
    "wren3-1mw6fp0": (True, True, True),
    "wren3-1mdeqxi": (True, True, True),
    "wren3-1lttz6c": (True, False, False),
    "wren3-1n0w2aj": (True, True, False),
    "wren3-1m8ckns": (True, False, False),
    "wren3-1mmr1fc": (True, True, False),
    "wren3-1n4sg1v": (True, True, True),
}


def main() -> int:
    cards = {
        json.loads(line)["audit_id"]
        for line in (OUT.parent / "annotator_items.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    missing = sorted(cards - set(LABELS))
    extra = sorted(set(LABELS) - cards)
    if missing or extra:
        raise SystemExit(f"label mismatch missing={missing} extra={extra}")
    rows = []
    for audit_id, (post_relevant, parent_relevant, expressible) in LABELS.items():
        rows.append(
            {
                "audit_id": audit_id,
                "post_relevant": post_relevant,
                "parent_relevant": parent_relevant,
                "ordinary_reply_expressible": expressible,
                "annotator_id": "a1",
                "blind": True,
            }
        )
    OUT.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    print(json.dumps({"n": len(rows), "path": str(OUT)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
