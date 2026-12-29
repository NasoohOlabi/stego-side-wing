"""Prepare offline, counterbalanced human-review forms. No publication or data collection."""

from __future__ import annotations

import argparse
import json
import random
import secrets
from collections import Counter
from pathlib import Path
from statistics import mean
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import BaseModel, ConfigDict, Field

TEMPLATE = Path(__file__).with_name("transport_review_form.html")
Row = dict[str, Any]


class Rating(BaseModel):
    """One anonymous numerical assessment after mapping the hidden display order."""

    model_config = ConfigDict(extra="forbid")
    pair_id: str
    relevance_delta: int = Field(ge=-4, le=4)
    writing_delta: int = Field(ge=-4, le=4)
    preference: str


def visible(row: Row, side: str) -> Row:
    title, _, parent = row["thread_context"].partition("\n\n")
    return {
        "title": row["thread_context"] if row["root"] else title,
        "parent": "" if row["root"] else parent,
        side: row["generated"],
        "B" if side == "A" else "A": row["historical"],
    }


def _blind(row: Row, side: str) -> Row:
    # Identical property order makes the JSON representation neutral too.
    text = visible(row, side)
    return {k: text[k] for k in ("title", "parent", "A", "B")}


def html(form: str, items: list[Row]) -> str:
    fields = json.dumps({"form": form, "pairs": items}, ensure_ascii=True)
    safe = fields.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    page = TEMPLATE.read_text(encoding="utf-8")
    if page.count("__REVIEW_DATA__") != 1:
        raise ValueError("Invalid template")
    return page.replace("__REVIEW_DATA__", safe)


def make_forms(pairs: list[Row], seed: int) -> tuple[dict[str, str], dict[str, list[Row]]]:
    rng = random.Random(seed)
    items = list(pairs)
    rng.shuffle(items)
    pages: dict[str, str] = {}
    mapping: dict[str, list[Row]] = {}
    for start in range(0, len(items), 20):
        chunk = items[start : start + 20]
        sides = list(("AB" * 10)[: len(chunk)])
        rng.shuffle(sides)
        for version in ("X", "Y"):
            name = f"set-{1 + start // 20:02}-{version}-{rng.getrandbits(32):08x}"
            data = list(zip(chunk, sides, strict=True))
            rng.shuffle(data)
            pages[name] = html(name, [_blind(p, side) for p, side in data])
            mapping[name] = [{"pair_id": p["pair_id"], "side": side} for p, side in data]
            sides = ["B" if s == "A" else "A" for s in sides]
    return pages, mapping


def prepare(root: Path) -> None:
    folder = root / "writing"
    slate = json.loads((folder / "slate.json").read_bytes())
    private = folder / "private-review-key.json"
    seed = json.loads(private.read_bytes())["seed"] if private.exists() else secrets.randbits(64)
    pages, mapping = make_forms(slate["pairs"], seed)
    key = {"seed": seed, "forms": mapping}
    if private.exists() and json.loads(private.read_bytes()) != key:
        raise ValueError("The study set changed after assigning the review forms")
    private.write_text(json.dumps(key, indent=2), encoding="utf-8")
    out = folder / "human-forms"
    out.mkdir(exist_ok=True)
    with ZipFile(folder / "human-forms.zip", "w", compression=ZIP_DEFLATED) as bundle:
        for name, text in pages.items():
            (out / f"{name}.html").write_bytes(text.encode())
            bundle.writestr(f"{name}.html", text)


def grade(entry: Row, assignment: Row) -> Rating | None:
    if entry == {"skip": True} or not entry:
        return None
    if set(entry) != {"fitA", "qualityA", "fitB", "qualityB", "preference"}:
        raise ValueError("Incomplete pair. Resume the review before grading.")
    if any(entry[k] not in ("1", "2", "3", "4", "5") for k in entry if k != "preference"):
        raise ValueError("Invalid scale value")
    left = assignment["side"]
    right = "B" if left == "A" else "A"
    names = {f"Reply {left}": "generated", f"Reply {right}": "historical", "Tie": "tie"}
    if entry["preference"] not in names:
        raise ValueError("Invalid preference")
    return Rating(
        pair_id=assignment["pair_id"],
        relevance_delta=int(entry["fit" + left]) - int(entry["fit" + right]),
        writing_delta=int(entry["quality" + left]) - int(entry["quality" + right]),
        preference=names[entry["preference"]],
    )


def score(root: Path, responses: Path, output: Path) -> None:
    forms = json.loads((root / "writing/private-review-key.json").read_bytes())["forms"]
    raw = json.loads(responses.read_bytes())
    answers = forms[raw["form"]]
    ratings = [grade(r, a) for r, a in zip(raw["ratings"], answers, strict=True)]
    kept = [entry for entry in ratings if entry is not None]
    summary = {
        "form": raw["form"],
        "answered": len(kept),
        "assigned": len(ratings),
        "preferences": dict(Counter(r.preference for r in kept)),
        "relevance_delta": mean(r.relevance_delta for r in kept) if kept else None,
        "writing_delta": mean(r.writing_delta for r in kept) if kept else None,
        "ratings": [row.model_dump() for row in kept],
    }
    with output.open("x", encoding="utf-8") as file:
        json.dump(summary, file, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--ratings", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.ratings and args.output:
        score(args.root, args.ratings, args.output)
    elif args.ratings or args.output:
        parser.error("Provide --ratings and --output together")
    else:
        prepare(args.root)
