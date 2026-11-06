"""WREN G0-G3 factorial arms: frozen parents, writing style, payload pressure."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, validate_call

from services.wren_parent_fit import select_stratified_post_ids
from workflows.utils.workflow_llm_prompts import stego_encode_prompts_for_style

WrenArmId = Literal["G0", "G1", "G2", "G3"]
SCREEN_PER_CELL = 12
SCREEN_SEED = 20260919
STYLE_BY_ARM: dict[WrenArmId, str] = {
    "G0": "wren_g0",
    "G1": "natural",
    "G2": "wren_g2",
    "G3": "wren_g3",
}


class WrenArmSpec(BaseModel):
    """One cell in the W1 writing x payload factorial."""

    model_config = ConfigDict(frozen=True)
    arm_id: WrenArmId
    prompt_style: str
    payload_bearing: bool
    verify_receiver: bool
    diagnostic_control: bool
    writing: Literal["natural", "minimal"]


class WrenFrozenPost(BaseModel):
    """Parent, codebook, and angle held fixed across G0-G3."""

    post_id: str
    pair_id: str
    parent_id: str | None = None
    parent_body: str
    post_title: str = ""
    post_body: str = ""
    selected_angle: dict[str, Any] = Field(default_factory=dict)
    stegotext: str = ""
    source_output_file: str = ""


@validate_call
def arm_spec(arm_id: WrenArmId) -> WrenArmSpec:
    payload = arm_id in {"G1", "G3"}
    return WrenArmSpec(
        arm_id=arm_id,
        prompt_style=STYLE_BY_ARM[arm_id],
        payload_bearing=payload,
        verify_receiver=payload,
        diagnostic_control=not payload,
        writing="minimal" if arm_id in {"G2", "G3"} else "natural",
    )


def all_arm_specs() -> list[WrenArmSpec]:
    return [arm_spec(arm) for arm in ("G0", "G1", "G2", "G3")]


def freeze_screen_post_ids(cells: dict[str, tuple[bool, bool]]) -> list[str]:
    return select_stratified_post_ids(cells, per_cell=SCREEN_PER_CELL, seed=SCREEN_SEED)


def _format(template: str, fields: dict[str, str]) -> str:
    return template.format(**fields)


@validate_call
def render_arm_prompts(
    arm_id: WrenArmId,
    *,
    title: str,
    author: str,
    selftext: str,
    chain_section: str,
    angle: dict[str, Any] | None = None,
    best_match: str = "",
) -> tuple[str, str]:
    spec = arm_spec(arm_id)
    enc = stego_encode_prompts_for_style(spec.prompt_style)
    payload = angle if spec.payload_bearing else {}
    angle = payload or {}
    fields = {
        "title": title,
        "author": author,
        "selftext": selftext,
        "chain_section": chain_section,
        "best_match": best_match if spec.payload_bearing else "",
        "target_category": str(angle.get("category") or ""),
        "target_tangent": str(angle.get("tangent") or ""),
        "target_source_quote": str(angle.get("source_quote") or ""),
        "tangent": str(angle.get("tangent") or ""),
        "category": str(angle.get("category") or ""),
        "source_quote": str(angle.get("source_quote") or ""),
    }
    return _format(enc.user_template, fields), _format(enc.system_template, fields)


def prompt_contains_target_angle(text: str) -> bool:
    markers = ("Target Angle", "target angle", "Tangent:")
    return any(marker in text for marker in markers)


def chain_section_from_parent(parent_body: str, name: str = "parent") -> str:
    body = parent_body.strip()
    if not body:
        return ""
    return f"\n---\n{name} commented:\n{body}"
