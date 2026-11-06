"""Apply remaining WREN offline workstreams: prompts JSON, splits, traces, W2, parent-fit."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.wren_acceptance import summarize_saved_acceptances  # noqa: E402
from services.wren_experiment import dump_jsonl  # noqa: E402
from services.wren_pilot import freeze_screen_post_ids, render_arm_prompts  # noqa: E402
from services.wren_split import freeze_split, power_from_cells  # noqa: E402
from services.wren_writing import all_w2_edits, heuristic_rhetorical_labels  # noqa: E402
from workflows.utils.workflow_llm_prompts import (  # noqa: E402
    default_workflow_llm_prompts,
    load_workflow_llm_prompts_from_path,
    save_workflow_llm_prompts_to_path,
    workflow_llm_prompts_path,
)

J1 = ROOT / (
    "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
    "/comparison_dataset"
)
OUT = ROOT / "docs/reports/project-wren"


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _sync_prompts() -> dict[str, Any]:
    path = workflow_llm_prompts_path()
    current = load_workflow_llm_prompts_from_path(path)
    defaults = default_workflow_llm_prompts()
    updated = current.model_copy(update={"wren_encode": defaults.wren_encode})
    save_workflow_llm_prompts_to_path(path, updated)
    g1_match = updated.wren_encode.g1_baseline.system_template == updated.stego_encode.system_template
    return {"path": str(path), "g1_matches_production": g1_match, "version": updated.version}


def _cells() -> dict[str, tuple[bool, bool]]:
    judgments = {row["task_id"]: row for row in _load(J1 / "codex_judgments/standout_judgments.jsonl")}
    by_post: dict[str, dict[str, bool]] = defaultdict(dict)
    for judgment in judgments.values():
        index = int(judgment["answer"]["inserted_index"])
        hit = judgment["result"]["inserted_index"] == index
        by_post[str(judgment["post_id"])][str(judgment["method"])] = hit
    return {
        post_id: (flags.get("our_method") is True, flags.get("zlg") is True)
        for post_id, flags in by_post.items()
        if "our_method" in flags and "zlg" in flags
    }


def _write_split(cells: dict[str, tuple[bool, bool]]) -> dict[str, Any]:
    split = freeze_split(cells)
    ours_only = sum(ours and not zlg for ours, zlg in cells.values())
    zlg_only = sum(zlg and not ours for ours, zlg in cells.values())
    power = power_from_cells(ours_only, zlg_only, len(cells))
    payload = {**split.model_dump(), "power": power.model_dump()}
    path = OUT / "wren_split.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return {"n_diagnosis": len(split.diagnosis_pool), "screen_48": len(split.screen_48), "power": power.model_dump()}


def _source_object(path: Path, stegotext: str) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else [raw]
    return next(item for item in items if item.get("stegoText") == stegotext)


def _w4() -> dict[str, Any]:
    rows = [row for row in _load(J1 / "paired_rows.jsonl") if row.get("method") == "our_method"]
    sources: list[dict[str, Any]] = []
    missing = 0
    for row in rows:
        try:
            sources.append(_source_object(Path(str(row["source_output_file"])), str(row["stegotext"])))
        except (OSError, StopIteration, json.JSONDecodeError, KeyError, TypeError):
            missing += 1
    summary = summarize_saved_acceptances(sources)
    payload = {**summary.model_dump(), "source_load_failures": missing}
    (OUT / "w4_acceptance_traces.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def _w2_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        text = str(row.get("stegotext") or "")
        if not text.strip():
            continue
        edits = [item.model_dump() for item in all_w2_edits(text)]
        labels = heuristic_rhetorical_labels(text).model_dump()
        out.append({"post_id": row.get("post_id"), "original_labels": labels, "edits": edits})
    return out


def _w2() -> dict[str, Any]:
    cells = _cells()
    screen = set(freeze_screen_post_ids(cells))
    rows = [
        row
        for row in _load(J1 / "paired_rows.jsonl")
        if row.get("method") == "our_method" and row.get("post_id") in screen
    ]
    packet = _w2_from_rows(rows)
    (OUT / "w2_edits.jsonl").write_text(dump_jsonl(packet), encoding="utf-8")
    feasible = {
        treatment: sum(any(edit["treatment"] == treatment and edit["feasible"] for edit in row["edits"]) for row in packet)
        for treatment in ("opener_only", "structural", "length_only")
    }
    summary = {"n": len(packet), "feasible": feasible}
    (OUT / "w2_edits_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def _prompt_diffs() -> dict[str, Any]:
    user, system = render_arm_prompts("G3", title="t", author="a", selftext="b", chain_section="")
    payload = {
        "g0_omits_target_angle_section": "Target Angle" not in render_arm_prompts(
            "G0", title="t", author="a", selftext="b", chain_section=""
        )[0],
        "g3_system_has_local_act": "local conversational act" in system,
        "g3_user_chars": len(user),
    }
    (OUT / "wren2_prompt_smoke.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-prompts", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {}
    if not args.skip_prompts:
        report["prompts"] = _sync_prompts()
    cells = _cells()
    report["split"] = _write_split(cells)
    report["w4"] = _w4()
    report["w2"] = _w2()
    report["prompt_smoke"] = _prompt_diffs()
    (OUT / "offline_workstreams.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
