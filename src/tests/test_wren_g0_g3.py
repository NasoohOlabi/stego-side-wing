"""G0-G3 prompt arms and factorial accounting."""

from __future__ import annotations

from pathlib import Path

from infrastructure.config import get_workflow_stego_prompt_style
from services.wren_experiment import CarrierOutcome
from services.wren_g0_g3 import (
    WrenArmAttempt,
    arm_outcome,
    arm_specs,
    development_post_ids,
    first_draft_text,
    persist_wren_encode_to_config,
    summarize_arms,
)
from workflows.utils.workflow_llm_prompts import (
    default_workflow_llm_prompts,
    reload_prompts,
    save_workflow_llm_prompts_to_path,
    stego_encode_prompts_for_style,
)


def test_arm_specs_are_the_w1_factorial() -> None:
    names = [spec.name for spec in arm_specs()]
    assert names == ["G0", "G1", "G2", "G3"]
    by_name = {spec.name: spec for spec in arm_specs()}
    assert by_name["G0"].payload_bearing is False
    assert by_name["G1"].payload_bearing is True
    assert by_name["G1"].prompt_style == "natural"
    assert by_name["G2"].verify_receiver is False
    assert by_name["G3"].verify_receiver is True


def test_g0_keeps_natural_recipe_without_angle(
    clear_workflow_capacity_env: None,
) -> None:
    g0 = stego_encode_prompts_for_style("wren_g0")
    g1 = stego_encode_prompts_for_style("natural")
    assert "subject" in g0.system_template
    assert "emotion" in g0.system_template
    assert "no hidden target angle" in g0.system_template.lower()
    assert "{tangent}" not in g0.system_template
    assert "Target Angle" not in g0.user_template
    assert "Target Angle" in g1.user_template


def test_g2_g3_drop_subject_action_emotion_recipe(
    clear_workflow_capacity_env: None,
) -> None:
    g2 = stego_encode_prompts_for_style("wren_g2")
    g3 = stego_encode_prompts_for_style("wren_g3")
    assert "subject-action-emotion" in g2.system_template
    assert "local conversational act" in g2.system_template
    assert "{tangent}" not in g2.system_template
    assert "{tangent}" in g3.system_template
    assert "Target Angle" in g3.user_template


def test_style_env_resolves_wren_g3(
    clear_workflow_capacity_env: None, monkeypatch
) -> None:
    monkeypatch.setenv("WORKFLOW_STEGO_PROMPT_STYLE", "wren_g3")
    assert get_workflow_stego_prompt_style() == "wren_g3"


def test_persist_writes_wren_encode_without_changing_production(tmp_path: Path) -> None:
    path = tmp_path / "workflow_llm_prompts.json"
    save_workflow_llm_prompts_to_path(path, default_workflow_llm_prompts())
    original = path.read_text(encoding="utf-8")
    persist_wren_encode_to_config(path)
    reload_prompts()
    text = path.read_text(encoding="utf-8")
    assert "wren_encode" in text
    assert "g0_control" in text
    assert "g3_minimal_payload" in text
    assert '"stego_encode"' in original


def test_no_payload_empty_draft_is_empty_output() -> None:
    outcome = arm_outcome(draft="", generation_error=None, verify=False, exact=None)
    assert outcome == CarrierOutcome.EMPTY_OUTPUT


def test_payload_arm_without_exact_decode_is_receiver_failure() -> None:
    outcome = arm_outcome(draft="hello there", generation_error=None, verify=True, exact=False)
    assert outcome == CarrierOutcome.RECEIVER_FAILURE


def test_summary_does_not_credit_empty_inserts() -> None:
    rows = [
        WrenArmAttempt(
            post_id="a",
            arm="G1",
            prompt_style="natural",
            payload_bearing=True,
            first_draft_text="ok",
            accepted_text="ok",
            accepted_exact=True,
            outcome=CarrierOutcome.SUCCESSFUL_CARRIER,
        ),
        WrenArmAttempt(
            post_id="b",
            arm="G1",
            prompt_style="natural",
            payload_bearing=True,
            outcome=CarrierOutcome.EMPTY_OUTPUT,
        ),
    ]
    summary = summarize_arms(rows)["G1"]
    assert summary["n"] == 2
    assert summary["exact_recovery_n"] == 1
    assert summary["empty_n"] == 1


def test_first_draft_picks_first_nonempty() -> None:
    assert first_draft_text([{"texts": ["", "  alpha  ", "beta"]}]) == "alpha"


def test_development_ids_are_stratified_and_limitable() -> None:
    cells = {
        f"p{i}": flags
        for i, flags in enumerate(
            [(True, False)] * 20
            + [(True, True)] * 20
            + [(False, False)] * 20
            + [(False, True)] * 20
        )
    }
    selected = development_post_ids(cells, limit=8, per_cell=12)
    assert len(selected) == 8
    assert len(set(selected)) == 8
