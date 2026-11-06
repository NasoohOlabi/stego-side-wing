"""Extract a blinded 80-pair parent-fit audit packet from frozen J1 sources."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.wren_experiment import dump_jsonl  # noqa: E402
from services.wren_parent_fit import (  # noqa: E402
    ParentFitSealedKey,
    build_parent_fit_item,
    recover_parent_body,
    select_stratified_post_ids,
    selected_parent_from_chain,
)

DEFAULT_DATA = (
    ROOT
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge/comparison_dataset"
)


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _indexed(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(row["task_id"]): row for row in rows}


def _j1_cells(data: Path) -> dict[str, tuple[tuple[bool, bool], dict[str, Any]]]:
    rows = _load(data / "paired_rows.jsonl")
    judgments = _indexed(_load(data / "codex_judgments/standout_judgments.jsonl"))
    by_post: dict[str, dict[str, Any]] = defaultdict(dict)
    hits: dict[str, dict[str, bool]] = defaultdict(dict)
    for row in rows:
        by_post[str(row["post_id"])][str(row["method"])] = row
    for task_id, judgment in judgments.items():
        index = int(judgment["answer"]["inserted_index"])
        hit = judgment["result"]["inserted_index"] == index
        hits[str(judgment["post_id"])][str(judgment["method"])] = hit
        by_post[str(judgment["post_id"])][str(judgment["method"])]["judgment"] = judgment
        by_post[str(judgment["post_id"])][str(judgment["method"])]["task_id"] = task_id
    return {
        post_id: ((arms.get("our_method") is True, arms.get("zlg") is True), by_post[post_id])
        for post_id, arms in hits.items()
    }


def _source_parent_angle(row: dict[str, Any]) -> tuple[str | None, str, dict[str, Any], dict[str, Any]]:
    path = Path(str(row["source_output_file"]))
    objects = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(objects, list):
        objects = [objects]
    match = next(item for item in objects if item.get("stegoText") == row["stegotext"])
    embedding = match.get("embedding") or {}
    chain = (embedding.get("commentEmbedding") or {}).get("pickedCommentChain") or []
    parent_id, parent_body = selected_parent_from_chain(chain)
    angle = (embedding.get("angleEmbedding") or {}).get("selectedAngle") or {}
    generation = embedding.get("generationMeta") or {}
    return parent_id, parent_body, angle, generation


def _load_post(data: Path, post_id: str) -> dict[str, Any]:
    post_path = data.parent / "dataset" / f"{post_id}.json"
    if not post_path.exists():
        return {}
    post = json.loads(post_path.read_text(encoding="utf-8"))
    return post if isinstance(post, dict) else {}


def _fill_parent_body(
    data: Path, post_id: str, parent_id: str | None, parent_body: str
) -> tuple[str, str]:
    return recover_parent_body(_load_post(data, post_id), parent_id, parent_body)


def _packet_row(
    data: Path,
    post_id: str,
    arms: dict[str, Any],
    our_hit: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    row = arms["our_method"]
    parent_id, parent_body, angle, generation = _source_parent_angle(row)
    parent_body, recovery = _fill_parent_body(data, post_id, parent_id, parent_body)
    judgment = row.get("judgment") or {}
    fields = judgment.get("prompt_fields") or {}
    item = build_parent_fit_item(
        post_id=post_id,
        parent_id=parent_id,
        parent_body=parent_body,
        post_title=str(fields.get("post_title") or ""),
        post_body=str(fields.get("post_body") or ""),
        angle=angle,
        audit_id=f"wren3-{post_id}",
    )
    sealed = ParentFitSealedKey(
        audit_id=item.audit_id,
        post_id=post_id,
        pair_id=str(row["pair_id"]),
        method="our_method",
        j1_detected=our_hit,
    )
    payload = item.model_dump()
    payload["lexical_overlap_is_not_a_relevance_label"] = True
    payload["generation_style"] = generation.get("stego_prompt_style") or row.get("stego_prompt_style")
    payload["parent_recovery"] = recovery
    return payload, sealed.model_dump()


def _try_packet(
    data: Path, post_id: str, arms: dict[str, Any], our_hit: bool
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    try:
        return _packet_row(data, post_id, arms, our_hit)
    except (OSError, StopIteration, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA))
    parser.add_argument(
        "--out-dir",
        default=str(ROOT / "docs/reports/project-wren/parent_fit_audit"),
    )
    parser.add_argument("--per-cell", type=int, default=20)
    args = parser.parse_args()
    data = Path(args.data_dir)
    cells = _j1_cells(data)
    selected = select_stratified_post_ids(
        {post_id: flags for post_id, (flags, _) in cells.items()},
        per_cell=args.per_cell,
    )
    annotator: list[dict[str, Any]] = []
    sealed: list[dict[str, Any]] = []
    skipped = 0
    for post_id in selected:
        flags, arms = cells[post_id]
        packet = _try_packet(data, post_id, arms, flags[0])
        if packet is None:
            skipped += 1
            continue
        annotator.append(packet[0])
        sealed.append(packet[1])
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "annotator_items.jsonl").write_text(dump_jsonl(annotator), encoding="utf-8")
    (out / "sealed_key.jsonl").write_text(dump_jsonl(sealed), encoding="utf-8")
    empty_parent = sum(not str(item.get("parent_body") or "").strip() for item in annotator)
    manifest = {
        "n": len(annotator),
        "skipped": skipped,
        "empty_parent_body": empty_parent,
        "blind": True,
        "labels": ["post_relevant", "parent_relevant", "ordinary_reply_expressible"],
        "note": "Lexical overlap is automatic, not a relevance label. Keep sealed_key.jsonl closed until annotation is done.",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"n": len(annotator), "skipped": skipped, "empty_parent_body": empty_parent, "out_dir": str(out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
