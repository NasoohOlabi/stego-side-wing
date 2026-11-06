"""G0-G3 writing-mechanism factorial: shared parent, four prompt arms."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, validate_call

from services.wren_experiment import CarrierOutcome, classify_attempt
from services.wren_parent_fit import recover_parent_body, selected_parent_from_chain
from services.wren_parent_fit import select_stratified_post_ids
from workflows.utils.workflow_llm_prompts import (
    default_wren_encode_arms,
    load_workflow_llm_prompts_from_path,
    reload_prompts,
    save_workflow_llm_prompts_to_path,
    workflow_llm_prompts_path,
)

J1_DATA = (
    Path(__file__).resolve().parents[2]
    / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
    / "comparison_dataset"
)
DEV_PER_CELL = 12
PILOT_SEED_PAYLOAD = "wren-g0g3-seed0"


class WrenArmSpec(BaseModel):
    """One cell of the W1 factorial."""

    model_config = ConfigDict(frozen=True)
    name: Literal["G0", "G1", "G2", "G3", "G4", "G5", "BARB"]
    prompt_style: str
    payload_bearing: bool
    verify_receiver: bool


class WrenArmAttempt(BaseModel):
    """One generated arm on a frozen post, with first-draft and accepted text."""

    post_id: str
    arm: str
    prompt_style: str
    payload_bearing: bool
    first_draft_text: str = ""
    accepted_text: str = ""
    first_draft_exact: bool | None = None
    accepted_exact: bool | None = None
    outcome: CarrierOutcome
    selected_parent_id: str | None = None
    selected_angle_idx: int | None = None
    error: str = ""
    candidate_count: int = 0


def arm_specs() -> list[WrenArmSpec]:
    return [
        WrenArmSpec(name="G0", prompt_style="wren_g0", payload_bearing=False, verify_receiver=False),
        WrenArmSpec(name="G1", prompt_style="natural", payload_bearing=True, verify_receiver=True),
        WrenArmSpec(name="G2", prompt_style="wren_g2", payload_bearing=False, verify_receiver=False),
        WrenArmSpec(name="G3", prompt_style="wren_g3", payload_bearing=True, verify_receiver=True),
    ]


def diagnostic_arm_specs() -> list[WrenArmSpec]:
    """G4/G5 example-conditioning and BARB payload diagnostic. Not the G0-G3 factorial."""
    return [
        WrenArmSpec(
            name="G4", prompt_style="wren_g4", payload_bearing=False, verify_receiver=False
        ),
        WrenArmSpec(
            name="G5", prompt_style="wren_g5", payload_bearing=True, verify_receiver=True
        ),
        WrenArmSpec(
            name="BARB", prompt_style="barb", payload_bearing=True, verify_receiver=True
        ),
    ]


def persist_wren_encode_to_config(path: Path | None = None) -> Path:
    """Write G0-G3 arms into the live prompt JSON. G1 copies production stego_encode."""
    target = path or workflow_llm_prompts_path()
    doc = load_workflow_llm_prompts_from_path(target)
    arms = default_wren_encode_arms().model_copy(update={"g1_baseline": doc.stego_encode})
    save_workflow_llm_prompts_to_path(
        target, doc.model_copy(update={"wren_encode": arms})
    )
    reload_prompts()
    return target


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def j1_our_rows(data: Path = J1_DATA) -> dict[str, dict[str, Any]]:
    rows = load_jsonl(data / "paired_rows.jsonl")
    return {str(row["post_id"]): row for row in rows if row.get("method") == "our_method"}


def j1_hit_cells(data: Path = J1_DATA) -> dict[str, tuple[bool, bool]]:
    judgments = load_jsonl(data / "codex_judgments/standout_judgments.jsonl")
    hits: dict[str, dict[str, bool]] = {}
    for row in judgments:
        index = int(row["answer"]["inserted_index"])
        hit = row["result"]["inserted_index"] == index
        hits.setdefault(str(row["post_id"]), {})[str(row["method"])] = hit
    return {
        post_id: (arms.get("our_method") is True, arms.get("zlg") is True)
        for post_id, arms in hits.items()
    }


@validate_call
def development_post_ids(
    cells: dict[str, tuple[bool, bool]],
    limit: int = 0,
    per_cell: int = DEV_PER_CELL,
) -> list[str]:
    selected = select_stratified_post_ids(cells, per_cell=per_cell)
    return selected[:limit] if limit > 0 else selected


def post_from_source_row(row: dict[str, Any]) -> dict[str, Any]:
    item = source_item(row)
    post = item.get("post")
    if not isinstance(post, dict) or not post.get("angles"):
        raise ValueError(f"source row {row.get('post_id')} has no angles")
    return post


def source_item(row: dict[str, Any]) -> dict[str, Any]:
    path = Path(str(row["source_output_file"]))
    payload = json.loads(path.read_text(encoding="utf-8"))
    item = payload[0] if isinstance(payload, list) else payload
    if not isinstance(item, dict):
        raise ValueError(f"source row {row.get('post_id')} is not an object")
    return item


def selected_angle_idx(item: dict[str, Any]) -> int | None:
    selected = ((item.get("embedding") or {}).get("angleEmbedding") or {}).get("selectedAngle") or {}
    idx = selected.get("idx") if isinstance(selected, dict) else None
    return int(idx) if isinstance(idx, int) else None


def insert_parent_body(item: dict[str, Any], post: dict[str, Any]) -> str:
    chain = ((item.get("embedding") or {}).get("commentEmbedding") or {}).get("pickedCommentChain")
    parent_id, body = selected_parent_from_chain(chain)
    recovered, _reason = recover_parent_body(post, parent_id, body)
    return " ".join(str(recovered or "").split())


def frozen_payload(post_id: str) -> str:
    return f"{PILOT_SEED_PAYLOAD}:{post_id}"


def first_draft_text(groups: list[dict[str, Any]]) -> str:
    for group in groups:
        for text in group.get("texts") or []:
            if str(text).strip():
                return str(text).strip()
    return ""


def candidate_count(groups: list[dict[str, Any]]) -> int:
    return sum(len(group.get("texts") or []) for group in groups)


def accepted_text(validation: dict[str, Any]) -> str:
    accepted = validation.get("accepted_candidate") or {}
    return str(accepted.get("text") or "").strip()


def arm_outcome(
    *,
    draft: str,
    generation_error: str | None,
    verify: bool,
    exact: bool | None,
) -> CarrierOutcome:
    if not verify:
        return classify_attempt(draft, generation_error=generation_error)
    return classify_attempt(
        draft,
        generation_error=generation_error,
        receiver_ok=exact,
    )


def summarize_arms(attempts: list[WrenArmAttempt]) -> dict[str, Any]:
    by_arm: dict[str, list[WrenArmAttempt]] = {}
    for item in attempts:
        by_arm.setdefault(item.arm, []).append(item)
    return {arm: _arm_summary(rows) for arm, rows in sorted(by_arm.items())}


def _arm_summary(rows: list[WrenArmAttempt]) -> dict[str, Any]:
    emitted = [row for row in rows if row.first_draft_text]
    accepted = [row for row in rows if row.accepted_text]
    exact = [row for row in rows if row.accepted_exact is True]
    return {
        "n": len(rows),
        "emitted_n": len(emitted),
        "accepted_n": len(accepted),
        "exact_recovery_n": len(exact),
        "exact_recovery_rate": (len(exact) / len(rows)) if rows else None,
        "generation_failure_n": sum(row.outcome == CarrierOutcome.GENERATION_FAILURE for row in rows),
        "receiver_failure_n": sum(row.outcome == CarrierOutcome.RECEIVER_FAILURE for row in rows),
        "empty_n": sum(row.outcome == CarrierOutcome.EMPTY_OUTPUT for row in rows),
    }
