"""Exercise the held-out conversations and the same public-only path as the live study."""

import json
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path

import pytest

from workflows.pipelines.transport import SendOptions, send_messages
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.stego_codec import augment_post_with_selection_bits, flatten_nested_angles
from workflows.utils.text_utils import flatten_comments

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import analyze_transport_validity as analysis
import audit_transport_supplement as audit
import check_transport_interleaving as ordering
import check_transport_profiles as matched
import prepare_transport_validity as prep
import replay_transport_followups as extension
import review_transport_writing as review
import run_transport_interventions as fresh
import run_transport_repair as pilot
import run_transport_replications as replication
import summarize_transport_validity as stats
import summarize_transport_writing as writing
import transport_review_packets as forms
import transport_validity_inputs as inputs


def test_append_can_change_width_even_if_the_parent_indices_stay_put(panel):
    _, replies, records = _public(panel)
    votes = analysis.decision_map(records)
    assert analysis.wider_parents(panel) == set()
    roots = panel.posts["x00"]["comments"]
    roots.extend(_comment(f"extra{i}", "t3_x00", f"extra reply {i}") for i in range(7))
    assert analysis.wider_parents(panel) == {"x00"}
    baseline = analysis.replay(panel, inputs.make_feed(panel, replies), votes)
    growth = inputs.make_feed(panel, replies, change="append", affected=28)
    after = analysis.replay(panel, growth, votes)
    assert after != baseline
    stats_for_append = analysis.append_diagnostic(
        panel, replies, votes, {"baseline": baseline, "append_28": after}
    )
    assert stats_for_append == {
        "wider_posts": 1,
        "wider_replies": 4,
        "stable_only_matches_baseline": 1,
        "wider_only_matches_append": 1,
    }


def test_sensitivity_check_excludes_overlap_on_either_side_without_rematching():
    original = {
        "pair_id": "original",
        "generated": "The original answer",
        "historical": "A different reply",
        "whole_overlap": False,
        "eight_overlap": False,
        "historical_eight_overlap": False,
    }
    pairs = [original, {**original, "pair_id": "identical", "historical": "the ORIGINAL answer!"}]
    for reason in ("whole_overlap", "eight_overlap", "historical_eight_overlap"):
        pairs.append({**original, "pair_id": reason, reason: True})
    assert writing.without_source_matches({"pairs": pairs}) == {"original"}
    assert len(pairs) == 5


def test_at_cutoff_include_all_complete_batches_and_require_their_exports(tmp_path, monkeypatch):
    observed = []
    specs = {"batch-00": object(), "batch-01": object(), "batch-02": object()}
    monkeypatch.setattr(review, "assignments", lambda _: specs)
    sample = tmp_path / "replication" / "batch-01" / "sample-0000"
    sample.mkdir(parents=True)
    (sample / "result.json").write_text("{}")

    def missing_feed(root, key, spec):
        observed.append(key)
        raise FileNotFoundError("Missing source snapshot")

    monkeypatch.setattr(review, "panel_inputs", missing_feed)
    with pytest.raises(FileNotFoundError):
        review.prepare(tmp_path, completed_only=True)
    assert observed == ["batch-01"]
    with pytest.raises(FileNotFoundError):
        review.prepare(tmp_path)
    assert observed == ["batch-01", "batch-00"]


def test_report_uses_writing_results_only_for_the_identical_sample(tmp_path, monkeypatch):
    folder = tmp_path / "writing"
    folder.mkdir()
    (tmp_path / "public").mkdir()
    feed = tmp_path / "public/batch-00.json"
    feed.write_text("{}")
    meta = {"batches": {"batch-00": {"feed_sha256": stats.digest(feed)}}, "plan": "x"}
    slate = folder / "slate.json"
    slate.write_text(json.dumps(meta))
    models = {k: {"model": k} for k in ("qwen", "mistral")}
    (folder / "analysis.json").write_text(json.dumps(models))
    report = {"batches": {}, "plan_sha256": "x", "overall": {"calls": {}}}
    stats.attach_writing(tmp_path, report)
    assert "writing" not in report
    report["batches"]["batch-00"] = {}
    for model in models:
        (folder / model).mkdir()
        (folder / model / "manifest.json").write_text(
            json.dumps({"slate_sha256": stats.digest(slate)})
        )
    monkeypatch.setattr(stats, "verify_calls", lambda *args: {"calls": 6})
    stats.attach_writing(tmp_path, report)
    assert report["writing"] == models
    feed.write_text("changed")
    with pytest.raises(ValueError, match="after matching"):
        stats.attach_writing(tmp_path, report)


def _comment(key, parent, body):
    return {"id": key, "parent_id": parent, "body": body, "replies": [], "author": "history"}


def test_controls_withhold_original_roots_and_leaves_without_reparenting():
    roots = [_comment(f"a{i}", "t3_p", f"history at index {i}") for i in range(13)]
    roots[0]["replies"] = [_comment("nested", "t1_a0", "Child of the first comment")]
    selected = prep._holdouts(roots, "h")
    assert len(selected) == 4 and selected == prep._holdouts(roots, "h")
    assert selected[0]["parent_id"] == "t3_p"
    kept = prep._remove(roots, {c["id"] for c in selected})
    ids = {c["id"] for c in flatten_comments(kept)}
    assert len(ids) == 10
    assert all(c["id"] not in ids for c in selected)
    assert all(c["parent_id"] == "t3_p" or c["parent_id"][3:] in ids for c in selected)
    assert len(flatten_comments(roots)) == 14
    assert prep._holdouts(roots[:5], "h") == []


def _post(key):
    return {
        "id": key,
        "title": f"How about {key}?",
        "comments": [
            _comment(f"{key}x{i}", f"t3_{key}", f"Discussion about {key} number {i}.")
            for i in range(7)
        ],
        "angles": [
            {"source_quote": f"Discussion about {key}", "tangent": f"Topic for {key} number {i}"}
            for i in range(8)
        ],
    }


def _held(key):
    return [
        _comment(f"{key}h{i}", f"t3_{key}" if i == 0 else f"t1_{key}x{i}", f"My view on {key} {i}")
        for i in range(4)
    ]


@pytest.fixture
def panel(monkeypatch):
    monkeypatch.setenv("WORKFLOW_PAYLOAD_TRANSFORM", "plain")
    monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "post_level_v1")
    posts = {f"x{i:02d}": _post(f"x{i:02d}") for i in range(28)}
    return inputs.Panel(posts=posts, held={k: _held(k) for k in posts}, seed=77)


def test_control_leakage_fails_closed(panel):
    post = panel.posts["x00"]
    hold = panel.held["x00"]
    inputs.check_holdouts(post, hold)
    with pytest.raises(ValueError, match="duplicates"):
        inputs.check_holdouts(post, [{**hold[0], "body": post["comments"][2]["body"]}, *hold[1:]])
    with pytest.raises(ValueError, match="misplaced"):
        inputs.check_holdouts(post, [*hold[:3], {**hold[3], "parent_id": "t1_missing"}])
    post["angles"][0]["source_quote"] = "Out of bounds"
    with pytest.raises(ValueError, match="source quote"):
        inputs.check_holdouts(post, hold)


def _encode(*, bits, post, **kwargs):
    angle = augment_post_with_selection_bits(bits, post)["angleEmbedding"]["selectedAngle"]
    return {"succeeded": True, "stego_text": angle["tangent"]}


def _public(panel):
    expected = {0: "ABCDEFGH", 1: "QRSTUVWX"}
    sent = send_messages(
        _encode,
        expected,
        list(panel.posts.values()),
        "sender",
        inputs.PROFILE,
        SendOptions(max_frames_per_post=2),
    )
    assert sent["erasure_budget"]["within_budget"]
    assert [s["block_margins"] for s in sent["erasure_budget"]["streams"]] == [[12], [12]]
    replies, records = [], []
    for post in sent["posts"]:
        for node in flatten_comments(post["comments"]):
            if node["author"] == "sender":
                reply = inputs.Reply.from_row(post["id"], node)
                replies.append(reply)
                key = stable_hash([reply.body, flatten_nested_angles(post), True])
                records.append({"key": key, "index": int(reply.body.split()[-1])})
    return expected, replies, records


def test_order_drift_and_frozen_snapshots_use_real_receiver(panel):
    expected, replies, records = _public(panel)
    assert len(replies) == 112
    votes = analysis.decision_map(records)
    feed = inputs.make_feed(panel, replies)
    for p in feed:
        for node in flatten_comments(p["comments"]):
            if node["author"] == "sender":
                assert set(node) == {"author", "body", "parent_id", "replies"}
    baseline = analysis.replay(panel, feed, votes, match=records)
    assert analysis.summarize(baseline, expected)["complete"]
    changes = analysis.conversation_changes(panel, replies, votes)
    assert len(changes) == 30
    assert not analysis.summarize(changes["prepend_28"], expected)["complete"]
    for change in ("prepend", "append", "edit_source", "reverse"):
        assert changes[f"{change}_28_frozen"] == baseline
    assert changes["edit_source_28"] == baseline
    assert changes["delete_28_frozen"]["observed_replies"] < 112
    counts = stats.deletion_counts(
        {k: analysis.summarize(v, expected) for k, v in {"baseline": baseline, **changes}.items()}
    )
    assert counts["28"]["removed"] + counts["28"]["visible"] == 112
    assert counts["28"]["below_capacity"] == counts["28"]["visible"] > 0
    assert counts["28"]["processed"] == 0
    assert len(panel.posts["x00"]["comments"]) == 7


def test_empty_and_ordinary_traffic_never_inherit_a_positive_label(panel):
    negative = analysis.replay(panel, inputs.make_feed(panel, []), {})
    assert not negative["succeeded"] and not negative["messages"]
    controls = panel.controls(4)
    assert set(panel.controls(1)) < set(panel.controls(2)) < set(controls)
    assert len(controls) == 112
    records = [
        {
            "key": stable_hash([r.body, flatten_nested_angles(panel.posts[r.post_id]), True]),
            "index": 0,
        }
        for r in controls
    ]
    ordinary = analysis.replay(
        panel, inputs.make_feed(panel, controls), analysis.decision_map(records)
    )
    assert ordinary["observed_replies"] == 112
    assert ordinary["valid_packets"] > 0
    assert analysis.summarize(ordinary, {})["released"] == 0
    expected, replies, votes = _public(panel)
    good = analysis.replay(panel, inputs.make_feed(panel, replies), analysis.decision_map(votes))
    good["succeeded"] = False
    good["messages"].pop()
    assert analysis.summarize(good, {})["wrong"] == 1
    assert analysis.summarize(good, expected)["correct"] == 1


def test_replay_checks_every_exact_input_and_stops_on_conflicts(panel):
    _, replies, records = _public(panel)
    record = records[0]
    with pytest.raises(ValueError, match="conflicting"):
        analysis.decision_map([record, {**record, "index": 99}])
    with pytest.raises(ValueError, match="No matching"):
        analysis.replay(panel, inputs.make_feed(panel, replies), {})
    with pytest.raises(ValueError, match="every recorded"):
        analysis.replay(
            panel,
            inputs.make_feed(panel, replies),
            analysis.decision_map(records),
            match=records[:-1],
        )


def test_truncation_pairs_are_recorded_and_blindly_replayed(panel, tmp_path):
    expected, replies, records = _public(panel)
    original = analysis.decision_map(records)
    cases = fresh.edit_cases(panel, replies)
    assert len(cases) == 56
    assert all(replies[c.pair].post_id in panel.order()[:7] for c in cases)
    rows = []
    for case in cases:
        key = stable_hash([case.text, flatten_nested_angles(panel.posts[case.post_id]), True])
        rows.append(
            {
                "pair": case.pair,
                "arm": case.arm,
                "key": key,
                "index": original[key].index if case.arm == "original" else None,
            }
        )
    (tmp_path / "result.json").write_text(json.dumps({"pairs": rows}), encoding="utf-8")
    (tmp_path / "reception.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    results, counts = analysis.reply_changes(panel, replies, original, tmp_path)
    assert counts["pairs"] == 28 and counts["unclassified_after"] == 28
    assert counts["repeat_changed"] == 0
    assert analysis.summarize(results["reply_original"], expected)["complete"]
    assert results["reply_short"]["valid_packets"] == 84
    alternate = [analysis.Decision.model_validate(r) for r in rows]
    same = analysis.reply_changes(panel, replies, original, tmp_path, reclassified=alternate)
    assert same == (results, counts)
    alternate[0] = alternate[0].model_copy(update={"key": "other-question"})
    with pytest.raises(ValueError, match="different classifier inputs"):
        analysis.reply_changes(panel, replies, original, tmp_path, reclassified=alternate)
    rows[0]["key"] = "mismatch"
    (tmp_path / "result.json").write_text(json.dumps({"pairs": rows}), encoding="utf-8")
    with pytest.raises(ValueError, match="pairing"):
        analysis.reply_changes(panel, replies, original, tmp_path)


def _assigned_panel(panel, tmp_path):
    target = tmp_path / "panels"
    target.mkdir()
    rows = [
        prep.Candidate(
            post=post,
            withheld=panel.held[k],
            capacity=6,
            angle_hash=stable_hash(post["angles"]),
            source_sha256=stable_hash(post),
        )
        for k, post in panel.posts.items()
    ]
    spec = prep._batch(target / "batch-00", rows, 123)
    exclusions = prep._save(target / "exclusions.json", [])
    prep._save(
        target / "plan.json",
        {"batches": {"batch-00": {**spec, "domain": "news"}}, "excluded_sha256": exclusions},
    )
    return target


def test_pilot_replays_original_pass_and_checks_new_artifacts(panel, tmp_path, monkeypatch):
    from workflows.pipelines.transport import assemble_messages, observe_messages

    _assigned_panel(panel, tmp_path)
    name = "batch-00"
    spec = replication.assignments(tmp_path)[name]
    panel = inputs.panel_inputs(tmp_path, name, spec)
    folder = tmp_path / "replication" / name
    sample = folder / "sample-0000"
    sample.mkdir(parents=True)
    target = pilot.assigned_files(tmp_path, name)
    live = pilot.live
    live.write_json(
        folder / "manifest.json",
        {
            "settings": {**replication.settings(), "seed": spec.seed},
            "profile": inputs.PROFILE.model_dump(),
            "payload_file_sha256": spec.payloads,
            "prompt_file_sha256": replication.digest(
                live.ROOT / "config/workflow_llm_prompts.json"
            ),
        },
    )
    seen = []

    def generation(**kwargs):
        # Drop just the first half of thirteen bytes from stream zero.
        failed = len(seen) in range(0, 52, 4)
        row = {
            "key": live.generation_key(**kwargs),
            "post_id": kwargs["post"]["id"],
            "utc": datetime.now(UTC).isoformat(),
        }
        row.update({"succeeded": False} if failed else _encode(**kwargs))
        seen.append(row)
        live._append(sample / "generation.jsonl", row)
        return row

    def classify(*, stego_text, angles, strict_mode):
        key = stable_hash([stego_text, angles, strict_mode])
        vote = int(stego_text.split()[-1])
        live._append(sample / "reception.jsonl", {"key": key, "index": vote})
        return vote

    sent = send_messages(
        generation,
        target,
        list(panel.posts.values()),
        "sender",
        inputs.PROFILE,
        SendOptions(max_frames_per_post=2, ranked_validation=True),
    )
    observed = observe_messages(classify, sent["posts"], "sender", inputs.PROFILE)
    received = assemble_messages(observed, inputs.PROFILE, "plain")
    live.write_json(sample / "result.json", {"sender": sent, "receiver": received})
    inputs.export_replies(tmp_path, name, spec)
    plan = pilot.plan(tmp_path)
    item = plan["batches"][name]
    assert item["shortfall"] == 1 and item["before"]["correct"] == 1
    pilot._pin(tmp_path / "repair/plan.json", plan)
    turn = tmp_path / "repair" / name
    job = turn / "sample-0000"

    def record(role, key):
        data = {
            "prompt_hash": stable_hash(key),
            "system_prompt_hash": stable_hash("test"),
            "prompt_tokens": 1,
            "completion_tokens": 1,
        }
        live._append(
            job / "calls.jsonl",
            {**data, "role": role, "success": True, "utc": datetime.now(UTC).isoformat()},
        )
        live._append(
            turn / "turns.jsonl",
            {
                **data,
                "user_prompt": key,
                "system_message": "test",
                "model": pilot.SENDER_MODEL,
                "provider": "lm_studio",
                "endpoint": stats.ENDPOINT,
                "temperature": 0.7 if role == "generate" else 0,
                "response": "test",
                "finish_reason": "stop",
                "thinking_chars": 0,
            },
        )

    def configure(self, args, calls):
        def encode(**kwargs):
            key = live.generation_key(**kwargs)
            record("generate", key)
            return self.sender_log.record(
                key, {"succeeded": True, "stego_text": "new " + _encode(**kwargs)["stego_text"]}
            )

        def decode(*, stego_text, angles, strict_mode):
            key = stable_hash([stego_text, angles, strict_mode])
            record("receive", key)
            idx = int(stego_text.split()[-1])
            self.receiver_log.record(key, {"index": idx})
            return idx

        self.encode, self.decode = encode, decode

    monkeypatch.setattr(live, "configure_local_eval", lambda _: None)
    monkeypatch.setattr(live.EvaluationTrial, "_configure_adapters", configure)
    until = datetime.now(UTC) + timedelta(minutes=1)
    pilot.run_batch(tmp_path, name, spec, item, until)
    pilot.run_batch(tmp_path, name, spec, item, until)
    summary = pilot.summarize(tmp_path, plan)
    actual = summary["batches"][name]
    assert not summary["pending"] and actual["after"]["correct"] == 2
    assert actual["calls"]["calls"] == 2 and actual["attempts"] == actual["fresh"] == 1
    live.write_json(tmp_path / "repair/analysis.json", summary)

    def grouped(_root, key, phase):
        assert key == name and phase in ("replication", "repair")
        records = pilot.read_json_lines(
            (sample if phase == "replication" else job) / "reception.jsonl"
        )
        return records, {"questions": len(records)}

    monkeypatch.setattr(audit, "reader_answers", grouped)
    alternate = audit.repaired_study(tmp_path)
    assert alternate["coverage"]["questions"] == 1
    assert alternate["batches"][name]["before"] == item["before"]
    assert alternate["batches"][name]["after"] == actual["after"]
    assert alternate["totals"]["gained_files"] == 1
    (job / "recovered-0.txt").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Inconsistent released files"):
        pilot.summarize(tmp_path, plan)
    live.write_json(turn / "manifest.json", {"model": "other"})
    with pytest.raises(ValueError, match="Changed repair settings"):
        pilot.summarize(tmp_path, plan)


def test_replicate_validates_frozen_assignments(panel, tmp_path):
    target = _assigned_panel(panel, tmp_path)
    spec = replication.assignments(tmp_path)["batch-00"]
    folder = target / "batch-00"
    spec.verify(folder)
    assert inputs.panel_inputs(tmp_path, "batch-00", spec).posts == panel.posts
    (folder / "input-0.txt").write_bytes(b"changed!")
    with pytest.raises(ValueError, match="Unmatched"):
        spec.verify(folder)
    plan = json.loads((target / "plan.json").read_bytes())
    plan["batches"]["batch-01"] = plan["batches"]["batch-00"]
    prep._save(target / "plan.json", plan)
    with pytest.raises(ValueError, match="Overlapping"):
        replication.assignments(tmp_path)


def test_matching_requires_same_parent_and_length_limit(panel):
    control = panel.controls(4)[0]
    assert review._closest([control], [control], "a") == (control, control)
    for changes in (
        {"post_id": "other"},
        {"parent_id": "unknown"},
        {"body": "too few"},
        {"body": "words " * 22},
    ):
        other = control.model_copy(update=changes)
        assert review._closest([control], [other], "a") is None
    poor_match = control.model_copy(update={"body": "much longer words here than the original"})
    assert review._closest([poor_match, control], [control], "b") == (control, control)


def test_ordinary_packets_are_grouped_by_remaining_check_bits(panel, tmp_path):
    _assigned_panel(panel, tmp_path)
    spec = replication.assignments(tmp_path)["batch-00"]
    spec.posts["x00"]["capacity"] = 8
    observations = [
        {"post_id": k, "packet": {"value": 0} if k == "x00" and i < 2 else None}
        for k in spec.posts
        for i in range(4)
    ]
    assert stats.control_checks(spec, observations) == {
        "0": {"observed": 108, "valid": 0},
        "2": {"observed": 4, "valid": 2},
    }
    with pytest.raises(ValueError, match="exactly four"):
        stats.control_checks(spec, observations[:-1])


def test_blinded_slate_has_six_tasks_per_post_and_order_reversal(panel):
    generated = [
        inputs.Reply(post_id=p, parent_id=None, body=f"Fresh opinion on {p}") for p in panel.posts
    ]
    matches = review.matches("batch-private", "news", panel, generated)
    chosen = review.choose({"batch-private": matches})
    assert len(chosen) == len({row.post_id for row in chosen}) == 28
    assert all(row.root for row in chosen)
    slate = {"pairs": [chosen[0].model_dump()]}
    tasks = review.tasks(slate, "local")
    assert len(tasks) == 6 and tasks == review.tasks(slate, "local")
    pairwise = [r for r in tasks if r["metric"] == "human_likeness"]
    assert {r["arm"] for r in pairwise} == {"historical", "generated"}
    for task in tasks:
        prompt = task["prompt"]
        assert "batch-private" not in prompt and chosen[0].pair_id not in prompt
        assert "speaker_id" not in prompt and "stream_id" not in prompt
    for task in pairwise:
        assert "Candidate A:\n" + getattr(chosen[0], task["arm"]) in task["prompt"]
        assert "Candidate B:\n" + getattr(chosen[0], task["other"]) in task["prompt"]


@pytest.mark.parametrize(
    ("a", "b", "result"),
    [
        ("generated", "generated", "generated"),
        ("historical", "historical", "historical"),
        ("generated", "historical", "always_first"),
        ("historical", "generated", "always_second"),
        ("tie", "tie", "tie"),
        ("generated", "tie", "tie_in_one_order"),
        (None, "generated", "invalid"),
    ],
)
def test_review_does_not_count_order_effects_as_preferences(a, b, result):
    assert writing.preference({"generated": a, "historical": b}) == result


def test_review_shards_reassemble_with_a_failed_call_and_unbalanced_lengths(tmp_path):
    tasks = [{"prompt": f"prompt {i}"} for i in range(11)]
    for i, task in enumerate(tasks):
        directory = tmp_path / f"worker-{i % 4}"
        directory.mkdir(exist_ok=True)
        key = stable_hash([task, "local", 192])
        review_rows = {
            "judgments": {"key": key, "value": 4 if i != 5 else None},
            "calls": {"id": i, "success": i != 5, "model": "local"},
        }
        if i != 5:
            review_rows["turns"] = {"user_prompt": task["prompt"]}
        for kind, row in review_rows.items():
            with (directory / f"{kind}.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps(row) + "\n")
    for _ in range(2):
        review.merge_slices(tmp_path, tasks, "local", 4)
    calls = review.read_json_lines(tmp_path / "calls.jsonl")
    turns = review.read_json_lines(tmp_path / "turns.jsonl")
    assert [c["id"] for c in calls] == list(range(11))
    assert [t["user_prompt"] for t in turns] == [f"prompt {i}" for i in range(11) if i != 5]
    with pytest.raises(ValueError, match="Wrong task"):
        review.merge_slices(tmp_path, tasks[::-1], "local", 4)


def test_missing_or_unexpected_review_turns_block_a_merge(tmp_path):
    tasks = [{"prompt": "review"}]
    directory = tmp_path / "worker-0"
    directory.mkdir()
    key = stable_hash([tasks[0], "local", 192])
    review._pin_lines(directory / "judgments.jsonl", [{"key": key, "value": 5}])
    review._pin_lines(directory / "calls.jsonl", [{"model": "local", "success": True}])
    with pytest.raises(ValueError, match="Unmatched"):
        review.merge_slices(tmp_path, tasks, "local", 1)
    review._pin_lines(directory / "turns.jsonl", [{"user_prompt": "review"}] * 2)
    with pytest.raises(ValueError, match="Additional"):
        review.merge_slices(tmp_path, tasks, "local", 1)
    assert not (tmp_path / "judgments.jsonl").exists()


def test_cluster_bootstrap_and_pairwise_exclusions():
    assert writing.paired_interval({"a": [1, 1, 1], "b": [2]}, 500) == [1, 2]
    assert writing.paired_interval({"a": [1, 1, 1, 3]}, 500) == [1.5, 1.5]
    summary = writing.score_summary(
        [
            {"batch": "a", "metric": {"generated": 3, "historical": 5}},
            {"batch": "b", "metric": None},
        ],
        "metric",
    )
    assert summary["valid"] == 1 and summary["mean_difference"] == -2
    first = [
        {"pair_id": i, "human_likeness": v}
        for i, v in enumerate(["historical", "tie", "always_first", "invalid"])
    ]
    agreement = writing.agreement(first, first)
    assert agreement["stable_agreement"] == 2 and agreement["common_valid"] == 3


def test_wilson_uses_batches_and_no_false_positives_still_has_uncertainty():
    assert stats.wilson(0, 30) == pytest.approx((0, 0.113513393))
    assert stats.wilson(30, 30) == pytest.approx((0.886486607, 1))
    with pytest.raises(ValueError, match="Invalid batch counts"):
        stats.wilson(31, 30)


def test_half_of_a_byte_does_not_count_and_conflicts_do_not_supply_data():
    def obs(index, value):
        return {"packet": {"stream_id": 1, "sequence": index, "value": value}}

    one = [obs(0, 0), obs(1, 1)]
    assert stats._coverage(one) == [0, 1]
    assert stats._coverage([*one, obs(0, 0), obs(2, 2), {"packet": None}]) == [0, 1]
    assert stats._coverage([*one, obs(0, 2)]) == [0, 0]


def test_archive_replay_enumerates_both_burst_endpoints_and_keeps_post_groups():
    rows = [extension.Observation(post_id=f"p{x // 2}", comment_id=f"c{x}") for x in range(10)]
    archive = extension.Archive(
        name="trial", observed=rows, expected={0: "a", 1: "b"}, profile=inputs.PROFILE
    )
    bursts = list(extension.survivors(archive, "burst", 20, 2))
    assert len(bursts) == 9
    assert bursts[0] == rows[2:] and bursts[-1] == rows[:-2]
    masked = list(extension.survivors(archive, "post", 40, 100))
    assert len(masked) == 100
    assert all(len(seq) == 6 and len({r.post_id for r in seq}) == 3 for seq in masked)
    assert masked == list(extension.survivors(archive, "post", 40, 100))


def test_sender_failures_account_for_both_fragment_positions():
    missing = {0, 1, 4, 6, 8}
    frames = [
        {"stream_id": 0, "sequence": i, "comment_id": None if i in missing else str(i)}
        for i in range(56)
    ]
    row = stats._per_stream(frames, {"messages": []}, 0, "text")
    assert row["missing_one"] == 3 and row["missing_both"] == 1
    assert row["usable_bytes"] == 24 and not row["good"]


def test_blinded_human_packets_balance_order_and_contain_no_key():
    pairs = [
        {
            "pair_id": f"private-{i}",
            "thread_context": "Subject\n\nParent",
            "root": False,
            "generated": f"Reply at {i}</script><script>bad()</script>",
            "historical": f"Other at {i}",
        }
        for i in range(20)
    ]
    pages, key = forms.make_forms(pairs, 666)
    assert len(pages) == 2
    orders = {}
    for packet, page in pages.items():
        data = json.loads(page.split('id="items">', 1)[1].split("</script>", 1)[0])
        assert data["form"] == packet and len(data["pairs"]) == 20
        assert "<script>bad()" not in page and "private-" not in page
        assert [x["side"] for x in key[packet]].count("A") == 10
        for item, record in zip(data["pairs"], key[packet], strict=True):
            assert list(item) == ["title", "parent", "A", "B"]
            assert item["parent"] == "Parent" and "bad()" in item[record["side"]]
            orders.setdefault(record["pair_id"], set()).add(record["side"])
    assert all(value == {"A", "B"} for value in orders.values())


def test_grading_does_not_count_skips_or_confuse_display_sides(tmp_path):
    answer = {"fitA": "3", "fitB": "5", "qualityA": "4", "qualityB": "5", "preference": "Reply A"}
    side_a = {"pair_id": "p", "side": "A"}
    side_b = {"pair_id": "p", "side": "B"}
    first, second = forms.grade(answer, side_a), forms.grade(answer, side_b)
    assert first.preference == "generated" and second.preference == "historical"
    assert first.writing_delta == -1 and second.relevance_delta == 2
    assert forms.grade({"skip": True}, side_a) is None
    with pytest.raises(ValueError, match="Invalid scale"):
        forms.grade({**answer, "fitA": "0"}, side_a)
    with pytest.raises(ValueError, match="Incomplete"):
        forms.grade({"fitA": "1"}, side_a)
    (tmp_path / "writing").mkdir()
    (tmp_path / "writing/private-review-key.json").write_text(
        json.dumps({"forms": {"f": [side_b, side_a]}})
    )
    path = tmp_path / "responses.json"
    path.write_text(json.dumps({"form": "f", "ratings": [answer, {"skip": True}]}))
    forms.score(tmp_path, path, tmp_path / "summary.json")
    result = json.loads((tmp_path / "summary.json").read_bytes())
    assert result["answered"] == 1 and result["preferences"] == {"historical": 1}


def test_profile_comparison_draws_disjoint_matched_threads(panel, tmp_path):
    target = _assigned_panel(panel, tmp_path)
    template = replication.assignments(tmp_path)["batch-00"]
    specs = {}
    for i, domain in enumerate(["news", "javahelp"] * 3):
        posts = {f"{i}-{key}": {**value, "capacity": 9} for key, value in template.posts.items()}
        specs[str(i)] = template.model_copy(update={"domain": domain, "posts": posts})
    groups = matched.panels(specs)
    assert len(groups) == 4
    assert len({key for group in groups for key, _ in group}) == 112
    for group in groups:
        assert sum(specs[b].domain == "news" for _, b in group) == 16
        assert sum(specs[b].domain == "javahelp" for _, b in group) == 12
    assert (target / "plan.json").is_file()


@pytest.mark.parametrize(("width", "planned"), [(4, 112), (8, 56)])
def test_profile_arms_have_fixed_settings_and_inputs(panel, tmp_path, monkeypatch, width, planned):
    parent = _assigned_panel(panel, tmp_path) / "batch-00"
    argv = matched.arm_arguments(parent, 123, width, datetime.now(UTC))
    monkeypatch.setattr(sys, "argv", argv[1:])
    parsed = replication.live._arguments()
    assert all(len(value) == 8 for value in parsed.file_payloads)
    assert parsed.seed == 123 and parsed.no_thinking and parsed.ranked_validation
    assert parsed.structured_replies and not parsed.compress and parsed.max_retries == 0
    assert parsed.roster_slot_bits == (1 if width == 4 else 0)
    assert parsed.max_frames_per_post == (2 if width == 4 else 1)
    assert replication.live.trial_profile(parsed).frame_count(8) * 2 == planned


def test_change_rates_distinguish_assignments_and_noops(panel):
    posts = panel.posts
    first = panel.order()[0]
    posts[first]["comments"] = posts[first]["comments"][:1]
    measured = stats._changes(panel)
    assert measured["reverse_7"] == 6 and measured["reverse_28"] == 27
    assert measured["delete_7"] == 7 and measured["append_28"] == 28


def test_sliding_bursts_match_every_interval_with_and_without_rejections():
    a, b = (0, 0), (1, 0)
    for row in product((a, b, None), repeat=5):
        for x, y in product(range(3), repeat=2):
            budget = Counter({a: x, b: y})
            observed = ordering.longest_windows(list(row), budget)
            for start, actual in enumerate(observed):
                counts = [Counter(row[start:end]) for end in range(start, len(row) + 1)]
                passes = [c[a] <= x and c[b] <= y for c in counts]
                assert passes == [i <= actual for i in range(len(passes))]
            assert budget == Counter({a: x, b: y})


def test_ordering_changes_only_bytes_and_keeps_rejected_positions():
    profile = ordering.TransportProfile(
        data_bytes=8, parity_bytes=4, interleave_depth=2, addressing="roster"
    )
    packets = ordering.encode_packets("01234567", 0, profile, compress=True)
    rows = [
        ordering.Observation(post_id="post", comment_id=str(i), packet=p if i != 3 else None)
        for i, p in enumerate(packets)
        if i != 0
    ]
    trial = extension.Archive(
        name="small", observed=rows, expected={0: "01234567"}, profile=profile
    )
    alternative = ordering.remap(trial, 1)
    assert alternative.observed != rows and alternative.observed[2].packet is None
    for case in (trial, alternative):
        limits = ordering.windows(case)
        summary = ordering.window_counts(limits)
        assert summary["all_starts"] <= summary["some_start"] < len(rows)
        checks = ordering.check_boundaries(case, limits, datetime.now(UTC) + timedelta(seconds=30))
        assert len(rows) < checks < len(rows) * 2
    with pytest.raises(ValueError, match="frame counts"):
        ordering.remap(trial, 3)
    with pytest.raises(ValueError, match="Nonunique"):
        ordering.windows(trial.model_copy(update={"observed": [*rows, rows[0]]}))
