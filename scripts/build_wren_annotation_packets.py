#!/usr/bin/env python3
"""Build empty Nasouh annotation packets. Does not copy a1 or heuristic labels."""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parent.parent
_SRC = _REPO / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from services.wren_experiment import dump_jsonl, sha256_text  # noqa: E402
from services.wren_g0_g3 import J1_DATA, j1_our_rows, load_jsonl, source_item  # noqa: E402
from services.wren_parent_fit import recover_parent_body, selected_parent_from_chain  # noqa: E402

J1_DATASET = J1_DATA.parent / "dataset"
PARENT_FIT = _REPO / "docs/reports/project-wren/parent_fit_audit"
RHETORICAL = _REPO / "docs/reports/project-wren/rhetorical_audit"
W2_PACKET = _REPO / "docs/reports/project-wren/w2_annotation"
W4_PACKET = _REPO / "docs/reports/project-wren/w4_annotation"
G0G3_ARMS = _REPO / "metrics/experiments/wren/g0_g3/g0_g3_live_20260919/arms"
TRACED_ARMS = _REPO / "metrics/experiments/wren/g0_g3/g0_g3_traced_screen48_20260920/arms"
QUOTA_PATH = _REPO / "docs/reports/project-wren/answers/parent_quota_screen48/parent_quota.jsonl"
CAPACITY_OUT = _REPO / "docs/reports/project-wren/answers/parent_quota_capacity_curves.json"
W2_EDITS = _REPO / "docs/reports/project-wren/w2_edits.jsonl"
SEED = 20260919
PAYLOAD_BITS = 32

PARENT_FIT_INSTRUCTIONS = """# Parent-fit labeling (Nasouh)

Blind 80-card audit of **actual selected parents**, not the concatenated comment corpus.

## Use
1. Open `cards.jsonl` (or `annotator_items.jsonl`). Each card has a post, the selected parent comment, and the selected angle fields.
2. Write answers only to `nasouh_labels.jsonl` in this folder.
3. Do **not** open `sealed_key.jsonl`, `joined.jsonl`, or `labels.jsonl` until you finish. `labels.jsonl` annotator `a1` is **not** you. Do not copy it.

## Labels (true/false)
- `post_relevant`: this distinction could plausibly belong somewhere in this post's discussion.
- `parent_relevant`: this distinction is a natural thing to say **as a reply to this parent**, not merely on-topic for the post.
- `ordinary_reply_expressible`: a person could express the distinction in one ordinary Reddit reply under this parent, without announcing an analytical task.

Lexical overlap numbers on the card are automatic. They are **not** relevance labels.

Keep `sealed_key.jsonl` sealed. After labels exist, join with `scripts/join_wren_parent_fit_labels.py` against `nasouh_labels.jsonl` only.

## CLI

```
uv run python scripts/label_wren_packets.py parent_fit
```

One card at a time. `y`/`n`, `s` skip item, `q` quit. Resume skips completed ids. Writes `nasouh_labels.jsonl` only. Never opens `sealed_key.jsonl`.
"""

W4_INSTRUCTIONS = """# W4 first-vs-accepted labels (Nasouh)

Blind labels on traced G1/G3 texts where the first draft differs from the accepted carrier. Role and arm are in `sealed_key.jsonl` — keep it closed.

## Use
1. Read `items.jsonl`.
2. Write answers only to `nasouh_labels.jsonl`.
3. Do not copy heuristic labels or `parent_fit_audit/labels.jsonl` annotator `a1`.

## Labels
Same constructs as the G0–G3 rhetorical sheet: `emotional_opening`, `broad_conclusion`, `parent_response`, `supported_specificity`, `conversational_act`.

## CLI

```
uv run python scripts/label_wren_packets.py w4
```

One item at a time. `y`/`n` plus the `conversational_act` enum. `s` skip item, `q` quit. Resume skips completed ids. Writes `nasouh_labels.jsonl` only. Never opens `sealed_key.jsonl`.
"""

RHETORICAL_INSTRUCTIONS = """# G0–G3 rhetorical labels (Nasouh)

Blind labels for emitted G0–G3 comments. Method, arm, J1, and decode outcome are in `sealed_key.jsonl` — keep it closed.

## Use
1. Read `items.jsonl`. Each row is one comment plus the post title and parent body.
2. Write answers only to `nasouh_labels.jsonl`.
3. Do not copy heuristic labels from `w2_edits.jsonl`.

## Labels
- `emotional_opening` (true/false): the first clause is an affective frame (Honestly / it feels like / heartbreaking, etc.) rather than a local reply move.
- `broad_conclusion` (true/false): the comment ends in a general thesis about “the whole situation / the real issue / how we treat X” instead of a local act.
- `parent_response` (true/false): the comment answers, questions, jokes with, or otherwise acts on **this parent**, not only the article.
- `supported_specificity` (true/false): a concrete detail already in the post or parent is used, not a generic moral.
- `conversational_act`: one of `statement`, `question`, `agreement`, `correction`, `joke`, `reaction`, `other`.

## CLI

```
uv run python scripts/label_wren_packets.py rhetorical
```

One comment at a time. `y`/`n` for the four booleans; type the `conversational_act` enum. `s` skip item, `q` quit. Resume skips completed ids. Writes `nasouh_labels.jsonl` only. Never opens `sealed_key.jsonl`.
"""

W2_INSTRUCTIONS = """# W2 dual-annotator sheet (Nasouh + second annotator)

Blind labels on original carriers **and** human controls. Treatment, method, and J1 are in `sealed_key.jsonl` — keep it closed. Heuristic labels in `docs/reports/project-wren/w2_edits.jsonl` are **not** answers.

Plan: two independent annotators on at least 60 texts, including human controls; adjudicate disagreements later. Do not fill the other annotator's file.

## Use
1. Read `items.jsonl`.
2. Nasouh writes `nasouh_labels.jsonl` only.
3. Second annotator writes `annotator2_labels.jsonl` only.
4. After both files are complete, a third pass adjudicates disagreements into `adjudicated_labels.jsonl` (leave that file empty for now).

## Labels
Same constructs as the G0–G3 rhetorical sheet: `emotional_opening`, `broad_conclusion`, `parent_response`, `supported_specificity`, `conversational_act`.

## CLI

```
uv run python scripts/label_wren_packets.py w2
uv run python scripts/label_wren_packets.py w2 --annotator annotator2
```

One item at a time. `y`/`n` plus the `conversational_act` enum. `s` skip item, `q` quit. Resume skips completed ids. Nasouh writes `nasouh_labels.jsonl` only; the second annotator writes `annotator2_labels.jsonl` only. Never opens `sealed_key.jsonl`.
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, payload: Any) -> None:
    _write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _load_post(post_id: str) -> dict[str, Any]:
    path = J1_DATASET / f"{post_id}.json"
    if not path.exists():
        return {}
    post = json.loads(path.read_text(encoding="utf-8"))
    return post if isinstance(post, dict) else {}


def _title(post: dict[str, Any], post_id: str) -> str:
    return str(post.get("title") or post_id)


def _parent_body(post: dict[str, Any], parent_id: str | None) -> str:
    body, _reason = recover_parent_body(post, parent_id, "")
    return " ".join(str(body or "").split())


def _blind_item(
    item_id: str, post: dict[str, Any], post_id: str, parent_id: str | None, text: str
) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "post_title": _title(post, post_id),
        "parent_body": _parent_body(post, parent_id),
        "comment_text": text,
    }


def _walk_comment_parents(
    comments: Any, parent_id: str | None = None
) -> list[tuple[dict[str, Any], str | None]]:
    rows: list[tuple[dict[str, Any], str | None]] = []
    if not isinstance(comments, list):
        return rows
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        rows.append((comment, parent_id))
        child_id = str(comment.get("id") or comment.get("name") or "") or None
        rows.extend(_walk_comment_parents(comment.get("replies"), child_id))
    return rows


def _shuffle_packet(
    items: list[dict[str, Any]], sealed: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    order = list(range(len(items)))
    random.Random(SEED).shuffle(order)
    return [items[i] for i in order], [sealed[i] for i in order]


def _empty_rhetorical(item_id: str, annotator_id: str) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "emotional_opening": None,
        "broad_conclusion": None,
        "parent_response": None,
        "supported_specificity": None,
        "conversational_act": None,
        "annotator_id": annotator_id,
        "blind": True,
    }


def build_parent_fit_nasouh() -> dict[str, int]:
    cards = load_jsonl(PARENT_FIT / "cards.jsonl")
    rows = [
        {
            "audit_id": row["audit_id"],
            "post_relevant": None,
            "parent_relevant": None,
            "ordinary_reply_expressible": None,
            "annotator_id": "nasouh",
            "blind": True,
        }
        for row in cards
    ]
    (PARENT_FIT / "nasouh_labels.jsonl").write_text(dump_jsonl(rows), encoding="utf-8")
    _write(PARENT_FIT / "LABELING.md", PARENT_FIT_INSTRUCTIONS)
    _write(
        PARENT_FIT / "DO_NOT_OPEN_BEFORE_LABELING.txt",
        "Keep sealed_key.jsonl and joined.jsonl closed.\n"
        "labels.jsonl annotator a1 is not Nasouh. Do not copy it.\n"
        "Write only nasouh_labels.jsonl.\n",
    )
    return {"n": len(rows)}


def build_rhetorical() -> dict[str, int]:
    items: list[dict[str, Any]] = []
    sealed: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []
    for post_dir in sorted(G0G3_ARMS.iterdir()):
        if not post_dir.is_dir():
            continue
        post_id = post_dir.name
        post = _load_post(post_id)
        for arm_path in sorted(post_dir.glob("G*.json")):
            row = json.loads(arm_path.read_text(encoding="utf-8"))
            text = str(row.get("accepted_text") or row.get("first_draft_text") or "").strip()
            if not text:
                continue
            parent_id = str(row.get("selected_parent_id") or "") or None
            item_id = sha256_text(f"g0g3:{post_id}:{row.get('arm')}:{text}")[:16]
            items.append(
                {
                    "item_id": item_id,
                    "post_title": _title(post, post_id),
                    "parent_body": _parent_body(post, parent_id),
                    "comment_text": text,
                }
            )
            sealed.append(
                {
                    "item_id": item_id,
                    "post_id": post_id,
                    "arm": row.get("arm"),
                    "outcome": row.get("outcome"),
                    "accepted_exact": row.get("accepted_exact"),
                    "text_is_accepted": bool(str(row.get("accepted_text") or "").strip()),
                }
            )
            labels.append(_empty_rhetorical(item_id, "nasouh"))
    rng = random.Random(SEED)
    order = list(range(len(items)))
    rng.shuffle(order)
    items = [items[i] for i in order]
    sealed = [sealed[i] for i in order]
    labels = [labels[i] for i in order]
    RHETORICAL.mkdir(parents=True, exist_ok=True)
    (RHETORICAL / "items.jsonl").write_text(dump_jsonl(items), encoding="utf-8")
    (RHETORICAL / "sealed_key.jsonl").write_text(dump_jsonl(sealed), encoding="utf-8")
    (RHETORICAL / "nasouh_labels.jsonl").write_text(dump_jsonl(labels), encoding="utf-8")
    _write(RHETORICAL / "LABELING.md", RHETORICAL_INSTRUCTIONS)
    return {"n": len(items)}


def _human_controls(
    post: dict[str, Any], banned: set[str], need: int
) -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = []
    for comment, parent_id in _walk_comment_parents(post.get("comments")):
        body = " ".join(str(comment.get("body") or "").split())
        if len(body.split()) < 8 or body in banned:
            continue
        out.append((body, parent_id))
        if len(out) >= need:
            break
    return out


def _historical_parent_id(post_id: str, rows: dict[str, dict[str, Any]]) -> str | None:
    row = rows.get(post_id)
    if not row:
        return None
    chain = ((source_item(row).get("embedding") or {}).get("commentEmbedding") or {}).get(
        "pickedCommentChain"
    )
    parent_id, _body = selected_parent_from_chain(chain)
    return parent_id


def _append_w2_row(
    items: list[dict[str, Any]],
    sealed: list[dict[str, Any]],
    *,
    post_id: str,
    post: dict[str, Any],
    text: str,
    parent_id: str | None,
    source: str,
    treatment: str | None,
) -> None:
    prefix = "original" if source == "our_original" else "human"
    item_id = sha256_text(f"w2-{prefix}:{post_id}:{text}")[:16]
    items.append(_blind_item(item_id, post, post_id, parent_id, text))
    sealed.append(
        {"item_id": item_id, "post_id": post_id, "source": source, "treatment": treatment}
    )


def build_w2() -> dict[str, int]:
    edits = load_jsonl(W2_EDITS)
    rows = j1_our_rows()
    items: list[dict[str, Any]] = []
    sealed: list[dict[str, Any]] = []
    for row in edits:
        _extend_w2_edit(items, sealed, row, rows)
    items, sealed = _shuffle_packet(items, sealed)
    _write_w2_files(items, sealed)
    n_human = sum(1 for row in sealed if row["source"] == "human_control")
    return {"n": len(items), "originals": len(edits), "human_controls": n_human}


def _extend_w2_edit(
    items: list[dict[str, Any]],
    sealed: list[dict[str, Any]],
    row: dict[str, Any],
    rows: dict[str, dict[str, Any]],
) -> None:
    post_id = str(row["post_id"])
    post = _load_post(post_id)
    original = next(edit for edit in row["edits"] if edit["treatment"] == "original")
    text = str(original["text"]).strip()
    _append_w2_row(
        items,
        sealed,
        post_id=post_id,
        post=post,
        text=text,
        parent_id=_historical_parent_id(post_id, rows),
        source="our_original",
        treatment="original",
    )
    _extend_w2_humans(items, sealed, post_id, post, {text})


def _extend_w2_humans(
    items: list[dict[str, Any]],
    sealed: list[dict[str, Any]],
    post_id: str,
    post: dict[str, Any],
    banned: set[str],
) -> None:
    for human, parent_id in _human_controls(post, banned, 1):
        _append_w2_row(
            items,
            sealed,
            post_id=post_id,
            post=post,
            text=human,
            parent_id=parent_id,
            source="human_control",
            treatment=None,
        )
        banned.add(human)


def _write_w2_files(items: list[dict[str, Any]], sealed: list[dict[str, Any]]) -> None:
    W2_PACKET.mkdir(parents=True, exist_ok=True)
    (W2_PACKET / "items.jsonl").write_text(dump_jsonl(items), encoding="utf-8")
    (W2_PACKET / "sealed_key.jsonl").write_text(dump_jsonl(sealed), encoding="utf-8")
    nasouh = [_empty_rhetorical(row["item_id"], "nasouh") for row in items]
    second = [_empty_rhetorical(row["item_id"], "annotator2") for row in items]
    (W2_PACKET / "nasouh_labels.jsonl").write_text(dump_jsonl(nasouh), encoding="utf-8")
    (W2_PACKET / "annotator2_labels.jsonl").write_text(dump_jsonl(second), encoding="utf-8")
    (W2_PACKET / "adjudicated_labels.jsonl").write_text("", encoding="utf-8")
    _write(W2_PACKET / "LABELING.md", W2_INSTRUCTIONS)


def _w4_differ_roles(row: dict[str, Any]) -> list[tuple[str, str]]:
    first = str(row.get("first_draft_text") or "").strip()
    accepted = str(row.get("accepted_text") or "").strip()
    if not first or not accepted or first == accepted:
        return []
    return [("first", first), ("accepted", accepted)]


def build_w4_acceptance() -> dict[str, int]:
    items: list[dict[str, Any]] = []
    sealed: list[dict[str, Any]] = []
    if not TRACED_ARMS.exists():
        return {"n": 0, "pairs": 0}
    for post_dir in sorted(TRACED_ARMS.iterdir()):
        if not post_dir.is_dir():
            continue
        _append_w4_post(items, sealed, post_dir)
    items, sealed = _shuffle_packet(items, sealed)
    _write_w4_files(items, sealed)
    return {"n": len(items), "pairs": len(items) // 2}


def _append_w4_post(
    items: list[dict[str, Any]], sealed: list[dict[str, Any]], post_dir: Path
) -> None:
    post_id = post_dir.name
    post = _load_post(post_id)
    for arm_path in (post_dir / "G1.json", post_dir / "G3.json"):
        if not arm_path.exists():
            continue
        row = json.loads(arm_path.read_text(encoding="utf-8"))
        parent_id = str(row.get("selected_parent_id") or "") or None
        for role, text in _w4_differ_roles(row):
            item_id = sha256_text(f"w4:{post_id}:{row.get('arm')}:{role}:{text}")[:16]
            items.append(_blind_item(item_id, post, post_id, parent_id, text))
            sealed.append(
                {
                    "item_id": item_id,
                    "post_id": post_id,
                    "arm": row.get("arm"),
                    "role": role,
                }
            )


def _write_w4_files(items: list[dict[str, Any]], sealed: list[dict[str, Any]]) -> None:
    W4_PACKET.mkdir(parents=True, exist_ok=True)
    (W4_PACKET / "items.jsonl").write_text(dump_jsonl(items), encoding="utf-8")
    (W4_PACKET / "sealed_key.jsonl").write_text(dump_jsonl(sealed), encoding="utf-8")
    labels = [_empty_rhetorical(row["item_id"], "nasouh") for row in items]
    (W4_PACKET / "nasouh_labels.jsonl").write_text(dump_jsonl(labels), encoding="utf-8")
    _write(W4_PACKET / "LABELING.md", W4_INSTRUCTIONS)


def build_capacity_curves() -> dict[str, Any]:
    rows = load_jsonl(QUOTA_PATH)
    by_k: dict[str, list[int]] = {"8": [], "16": [], "32": []}
    per_post: list[dict[str, Any]] = []
    for row in rows:
        cap = {str(k): int(v) for k, v in (row.get("capacity") or {}).items()}
        eligible = {str(k): int(v) for k, v in (row.get("eligible_parents") or {}).items()}
        per_post.append({"post_id": row["post_id"], "capacity_bits": cap, "eligible_parents": eligible})
        for key in by_k:
            if key in cap:
                by_k[key].append(cap[key])
    summary = {}
    for key, values in by_k.items():
        n = len(values)
        mean = sum(values) / n if n else 0.0
        comments = [math.ceil(PAYLOAD_BITS / bits) if bits else None for bits in values]
        summary[key] = {
            "n": n,
            "mean_bits_same_carrier": round(mean, 2),
            "min_bits": min(values) if values else None,
            "max_bits": max(values) if values else None,
            "equal_useful_payload_bits": PAYLOAD_BITS,
            "mean_comments_for_payload": round(sum(c or 0 for c in comments) / n, 2) if n else None,
        }
    payload = {
        "codec": "floor(log2(C))+floor(log2(K))",
        "note": (
            "Same-carrier bits from the eligibility diagnostic (frozen LUCID pool). "
            "Equal-useful-payload is comments needed to carry a fixed 32-bit payload "
            "at that per-comment bit rate. Bundle detectability was not measured. "
            "Parent-specific generation used this codec; it did not author new conversational entries."
        ),
        "by_quota": summary,
        "n_posts": len(rows),
        "per_post": per_post,
    }
    _write_json(CAPACITY_OUT, payload)
    return {"n_posts": len(rows), "by_quota": summary}


def main() -> int:
    report = {
        "parent_fit_nasouh": build_parent_fit_nasouh(),
        "rhetorical": build_rhetorical(),
        "w2": build_w2(),
        "w4_acceptance": build_w4_acceptance(),
        "capacity_curves": build_capacity_curves(),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
