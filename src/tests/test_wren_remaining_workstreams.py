"""WREN-2 prompt arms, W2 edits, W4 traces, W5 slates, and W6 freeze."""

from __future__ import annotations

from services.judge_slate_service import (
    build_standout,
    build_standout_parent_aware,
    build_standout_variant,
)
from services.wren_acceptance import (
    select_by_policy,
    summarize_saved_acceptances,
    traces_from_evaluation,
)
from services.wren_g0_g3 import diagnostic_arm_specs
from services.wren_parent_fit import recover_parent_body
from services.wren_pilot import all_arm_specs, prompt_contains_target_angle, render_arm_prompts
from services.wren_split import evaluate_gates, freeze_split, mcnemar_sample_size, power_from_cells
from services.wren_writing import all_w2_edits, word_count
from workflows.utils.workflow_llm_prompts import (
    default_workflow_llm_prompts,
    get_prompts,
    stego_encode_prompts_for_style,
)


def test_g1_matches_production_natural_prompts() -> None:
    doc = default_workflow_llm_prompts()
    assert doc.wren_encode.g1_baseline.system_template == doc.stego_encode.system_template
    assert doc.wren_encode.g1_baseline.user_template == doc.stego_encode.user_template
    natural = stego_encode_prompts_for_style("natural")
    assert "grounded, and reflective" in natural.system_template
    assert "who is reacting (subject)" in natural.system_template


def test_g0_g2_drop_angle_and_g3_drops_sae_recipe() -> None:
    g0_user, g0_system = render_arm_prompts(
        "G0", title="t", author="a", selftext="body", chain_section="\n---\nparent commented:\nhi"
    )
    _g2_user, g2_system = render_arm_prompts(
        "G2", title="t", author="a", selftext="body", chain_section="\n---\nparent commented:\nhi"
    )
    g3_user, g3_system = render_arm_prompts(
        "G3",
        title="t",
        author="a",
        selftext="body",
        chain_section="\n---\nparent commented:\nhi",
        angle={"category": "Politics", "tangent": "endowment ratio", "source_quote": "q"},
    )
    assert prompt_contains_target_angle(g0_user) is False
    assert "subject-action-emotion" in g2_system
    assert "who is reacting (subject)" not in g3_system
    assert prompt_contains_target_angle(g3_user) is True
    assert "endowment ratio" in g3_system
    assert "There is no hidden target angle" in g0_system


def test_no_payload_arms_are_diagnostic() -> None:
    specs = {item.arm_id: item for item in all_arm_specs()}
    assert specs["G0"].diagnostic_control is True
    assert specs["G1"].verify_receiver is True
    assert specs["G2"].payload_bearing is False
    assert specs["G3"].writing == "minimal"


def test_w2_logs_infeasible_opener_and_keeps_structural_length() -> None:
    original = "The tents and FEMA money are still the part that does not add up for me."
    edits = {item.treatment: item for item in all_w2_edits(original)}
    assert edits["opener_only"].feasible is False
    assert edits["structural"].feasible is True
    assert abs(edits["structural"].word_count - word_count(original)) <= 3
    opened = "Honestly, geography shouldn't define how we treat victims."
    assert all_w2_edits(opened)[1].feasible is True


def test_w4_saved_traces_and_selection_policies() -> None:
    sources = [
        {"embedding": {"senderAudit": {"candidate_validation": {
            "acceptance_source": "draft", "group_index": 0, "candidate_index": 0
        }}}},
        {"embedding": {"senderAudit": {"candidate_validation": {
            "acceptance_source": "context_sharpen", "group_index": 0, "candidate_index": 2
        }}}},
    ]
    summary = summarize_saved_acceptances(sources)
    assert summary.draft_n == 1
    assert summary.sharpen_n == 1
    assert summary.first_candidate_accepted_n == 1
    drafts = traces_from_evaluation(
        [
            {"group_index": 0, "candidate_index": 0, "text": "a", "accepted": False, "distance_bucket": "far"},
            {"group_index": 0, "candidate_index": 1, "text": "b", "accepted": True, "distance_bucket": "exact"},
        ]
    )
    assert select_by_policy(drafts, "first_draft").text == "a"
    assert select_by_policy(drafts, "existing_selected").text == "b"
    assert select_by_policy(drafts, "all_exact_decodable").text == "b"
    from services.wren_acceptance import shared_parent_decode_text

    wrapped = shared_parent_decode_text("Yeah that tracks.", "The tents are the issue.")
    assert wrapped.startswith("Parent comment (public thread):")
    assert "Yeah that tracks." in wrapped
    assert shared_parent_decode_text("hi", "") == "hi"


def test_parent_aware_slate_gives_every_candidate_a_parent() -> None:
    comments = [f"human comment {i:02d} here extra" for i in range(12)]
    ancestry = [(text, f"parent of {text}") for text in comments]
    post = {"title": "t", "selftext": "b", "subreddit": "news"}
    pair = {
        "our_method": {"pair_id": "1", "post_id": "p", "stegotext": "ours unique carrier"},
        "zlg": {"pair_id": "1", "post_id": "p", "stegotext": "zlg unique carrier"},
    }
    ours, zlg = build_standout_parent_aware(
        pair,
        post,
        ancestry,
        {"our_method": "selected parent ours", "zlg": "selected parent zlg"},
    )
    numbered = ours.prompt_fields["numbered_comments"]
    assert numbered.count("Parent:") == 10
    assert "selected parent ours" in numbered
    assert "selected parent zlg" in zlg.prompt_fields["numbered_comments"]
    slot = ours.answer["inserted_index"]
    assert ours.candidates[slot - 1]["text"] == "ours unique carrier"
    assert "Parent:" not in ours.candidates[slot - 1]["text"]
    humans = [row["text"] for row in ours.candidates if row["index"] != slot]
    humans_z = [row["text"] for row in zlg.candidates if row["index"] != slot]
    assert humans == humans_z


def test_g4_g5_add_examples_without_changing_g2_g3_systems(
    clear_workflow_capacity_env: None,
) -> None:
    g2 = stego_encode_prompts_for_style("wren_g2")
    g3 = stego_encode_prompts_for_style("wren_g3")
    g4 = stego_encode_prompts_for_style("wren_g4")
    g5 = stego_encode_prompts_for_style("wren_g5")
    barb = stego_encode_prompts_for_style("barb")
    assert g4.system_template == g2.system_template
    assert g5.system_template == g3.system_template
    assert "Human reply examples" in g4.user_template
    assert "Human reply examples" in g5.user_template
    assert "Target Angle" not in g4.user_template
    assert "Target Angle" in g5.user_template
    assert "BARB CONTRACT" in barb.system_template
    specs = {item.name: item for item in diagnostic_arm_specs()}
    assert specs["G4"].payload_bearing is False
    assert specs["G5"].verify_receiver is True
    assert specs["BARB"].prompt_style == "barb"
    comments = [f"human comment {i:02d} here extra" for i in range(12)]
    post = {"title": "t", "selftext": "b", "subreddit": "news"}
    pair = {
        "our_method": {"pair_id": "1", "post_id": "p", "stegotext": "ours unique carrier"},
        "zlg": {"pair_id": "1", "post_id": "p", "stegotext": "zlg unique carrier"},
    }
    base = build_standout(pair, post, comments)
    alt = build_standout_variant(pair, post, comments, slate_id="slate-b", slot_shift=1)
    assert base[0].prompt_fields["numbered_comments"] != alt[0].prompt_fields["numbered_comments"]
    assert alt[0].answer["inserted_index"] == alt[1].answer["inserted_index"]
    slot = alt[0].answer["inserted_index"]
    humans = [row["text"] for row in alt[0].candidates if row["index"] != slot]
    humans_z = [row["text"] for row in alt[1].candidates if row["index"] != slot]
    assert humans == humans_z


def test_w6_power_and_split_and_gates() -> None:
    cells = {f"p{i:03d}": (i % 2 == 0, i % 3 == 0) for i in range(244)}
    split = freeze_split(cells)
    assert len(split.screen_48) == 48
    assert len(split.expansion_120) == 120
    assert not set(split.screen_48) & set(split.held_out_of_244)
    assert mcnemar_sample_size(0.40) == 314
    power = power_from_cells(84, 27, 244)
    assert power.planned_n == 400
    assert power.adequate_for_10pt is True
    rejected = evaluate_gates(
        treatment="G3",
        j1_delta=-0.04,
        j1_ci_excludes_zero=True,
        recovery_delta=0.0,
        recovery_lower_ci=-0.01,
    )
    assert rejected.decision == "no-go"
    missing = evaluate_gates(
        treatment="none",
        j1_delta=None,
        j1_ci_excludes_zero=None,
        recovery_delta=None,
        recovery_lower_ci=None,
    )
    assert missing.decision == "inconclusive"


def test_w6_favorable_point_estimates_need_both_intervals() -> None:
    cases = [
        (None, -0.04),
        (True, None),
        (None, None),
    ]
    for j1_ci, recovery_ci in cases:
        result = evaluate_gates(
            treatment="candidate",
            j1_delta=-0.10,
            j1_ci_excludes_zero=j1_ci,
            recovery_delta=0.0,
            recovery_lower_ci=recovery_ci,
        )
        assert result.decision == "inconclusive"
    assert "missing_j1_ci" in evaluate_gates(
        treatment="candidate", j1_delta=-0.10, j1_ci_excludes_zero=None,
        recovery_delta=0.0, recovery_lower_ci=-0.10,
    ).reasons
    assert "missing_recovery_ci" in evaluate_gates(
        treatment="candidate", j1_delta=-0.10, j1_ci_excludes_zero=True,
        recovery_delta=0.0, recovery_lower_ci=None,
    ).reasons


def test_w6_gate_threshold_boundaries_and_definitive_no_go() -> None:
    at_point_boundary = evaluate_gates(
        treatment="candidate", j1_delta=-0.10, j1_ci_excludes_zero=True,
        recovery_delta=-0.03, recovery_lower_ci=-0.049,
    )
    assert at_point_boundary.decision == "go"
    at_lower_boundary = evaluate_gates(
        treatment="candidate", j1_delta=-0.10, j1_ci_excludes_zero=True,
        recovery_delta=0.0, recovery_lower_ci=-0.05,
    )
    assert at_lower_boundary.decision == "no-go"
    failed_point_with_missing_interval = evaluate_gates(
        treatment="candidate", j1_delta=-0.10, j1_ci_excludes_zero=True,
        recovery_delta=-0.031, recovery_lower_ci=None,
    )
    assert failed_point_with_missing_interval.decision == "no-go"


def test_parent_recovery_uses_post_when_chain_empty() -> None:
    post = {"title": "T", "selftext": "Body of the post.", "comments": []}
    body, reason = recover_parent_body(post, None, "")
    assert reason == "post_as_parent"
    assert "Body" in body


def test_disk_prompts_include_wren_arms() -> None:
    loaded = get_prompts()
    assert "local conversational act" in loaded.wren_encode.g3_minimal_payload.system_template
    assert loaded.wren_encode.g1_baseline.system_template == loaded.stego_encode.system_template


def _jsonl(path: str) -> list[dict]:
    import json
    from pathlib import Path

    text = Path(__file__).resolve().parents[2] / path
    if not text.exists():
        return []
    return [json.loads(line) for line in text.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_w2_packet_has_parent_bodies_and_empty_nasouh_labels() -> None:
    items = _jsonl("docs/reports/project-wren/w2_annotation/items.jsonl")
    labels = _jsonl("docs/reports/project-wren/w2_annotation/nasouh_labels.jsonl")
    assert len(items) >= 60
    assert all(str(row.get("parent_body") or "").strip() for row in items)
    assert all(row.get("comment_text") for row in items)
    assert {row["item_id"] for row in items} == {row["item_id"] for row in labels}
    assert all(row.get("emotional_opening") is None for row in labels)
    assert "arm" not in items[0] and "treatment" not in items[0]


def test_w4_acceptance_packet_is_unlabeled() -> None:
    items = _jsonl("docs/reports/project-wren/w4_annotation/items.jsonl")
    labels = _jsonl("docs/reports/project-wren/w4_annotation/nasouh_labels.jsonl")
    if not items:
        return
    assert all(str(row.get("parent_body") or "").strip() for row in items)
    assert "arm" not in items[0] and "role" not in items[0]
    assert all(row.get("emotional_opening") is None for row in labels)
