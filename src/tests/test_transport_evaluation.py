"""Live trial journal, replay and behavior evaluation without network access."""

import importlib.util
import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.transport_evaluation import (
    BehaviorSample,
    behavior_summary,
    loss_sweep,
    telemetry_payload,
    thread_reuse,
)
from workflows.errors import DecodeUnexpectedError
from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.stego_codec import augment_post_with_selection_bits
from workflows.utils.transport_codec import TransportProfile, encode_packets


def _script(name):
    path = Path(__file__).resolve().parents[2] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_telemetry_uses_only_request_statistics_and_never_pads():
    row = {
        "role": "receive",
        "success": True,
        "elapsed_ms": 1200,
        "prompt_tokens": 82,
        "completion_tokens": 4,
        "finish_reason": "stop",
        "model": "local",
        "http_status": 200,
        "error_kind": None,
        "prompt": "excluded",
    }
    data = telemetry_payload([row] * 1000, 32768)
    assert len(data) == 32768 and b"excluded" not in data
    assert json.loads(data.splitlines()[0])["elapsed_ms"] == 1200
    with pytest.raises(ValueError, match="Insufficient"):
        telemetry_payload([row], 32768)


def test_roster_cli_picks_one_placement_without_retrying_a_different_post(tmp_path, monkeypatch):
    module = _script("run_transport_eval")
    args = ["transport", "--model", "offline", "--run-dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args)
    assert module._arguments().placements == 2
    args.extend(["--roster-slot-bits", "1", "--max-frames-per-post", "2"])
    assert module._arguments().placements == 1
    args.extend(["--placements", "2"])
    with pytest.raises(SystemExit):
        module._arguments()


def test_file_input_preserves_newlines_and_bounds(tmp_path, monkeypatch):
    runner = _script("run_transport_eval")
    source = tmp_path / "input.txt"
    text = "رسالة\r\n" * 512
    source.write_bytes(text.encode())
    arguments = [
        "run",
        "--run-dir",
        str(tmp_path),
        "--model",
        "offline",
        "--streams",
        "1",
        "--compress",
        "--payload-file",
        str(source),
        "--payload-bytes",
        str(len(text.encode())),
    ]
    monkeypatch.setattr(sys, "argv", arguments)
    parsed = runner._arguments()
    assert parsed.file_payloads == [text]
    assert runner.trial_profile(parsed).sequence_bits < 10
    source.write_bytes(text.encode() + b"\n")
    with pytest.raises(SystemExit):
        runner._arguments()


def test_mixed_file_sizes_keep_independent_framing_and_exact_bytes(tmp_path, monkeypatch):
    module = _script("run_transport_eval")
    short, long = tmp_path / "short.txt", tmp_path / "long.txt"
    short.write_bytes("ع\r\n".encode())
    long.write_bytes(b"a" * 1024)
    args = ["transport", "--model", "offline", "--run-dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args)
    assert module._arguments().payload_bytes == 16
    args.extend(["--payload-file", str(short), "--payload-file", str(long)])
    parsed = module._arguments()
    profile = module.trial_profile(parsed)
    assert parsed.payload_bytes == 1024
    assert profile.sequence_bits == (profile.frame_count(1024) - 1).bit_length()
    assert module._payloads(parsed, random.Random(0)) == {0: "ع\r\n", 1: "a" * 1024}
    module.pin_trial_manifest(parsed, profile, {})
    assert json.loads((tmp_path / "manifest.json").read_bytes())["payload_file_bytes"] == [4, 1024]
    short.write_bytes(b"")
    with pytest.raises(SystemExit):
        module._arguments()


def test_archived_comments_use_the_tree_without_inventing_accounts():
    module = _script("analyze_transport_eval")
    post = {
        "id": "p",
        "comments": [
            {
                "id": "a",
                "body": "parent",
                "created_utc": 1,
                "replies": [{"id": "b", "body": "reply", "created_utc": 2}],
            }
        ],
    }
    rows = module.observed_comments(post)
    assert [r["parent_id"] for r in rows] == ["t3_p", "t1_a"]
    assert all(module.is_usable_comment(r) for r in rows)
    histories = {}
    _, controls, _ = module._controls(post, [rows[1]], random.Random(2), histories)
    assert len(controls) == 1 and controls[0].parent_body == "parent"
    assert histories == {}
    assert "parent_id" not in post["comments"][0]


def test_clean_input_has_only_its_own_comments():
    builder = _script("prepare_transport_posts")

    def comment(key, parent, body, **kwargs):
        return {"id": key, "parent_id": parent, "author": "reader", "body": body, **kwargs}

    valid = comment(
        "a",
        "t3_p",
        "thread text",
        replies=[
            comment("b", "t1_a", "response"),
            comment("other", "t1_z", "bad parent"),
        ],
    )
    original = {
        "id": "p",
        "title": "topic",
        "selftext": "Error: broken",
        "angles": [{"tangent": "stale"}],
        "search_results": ["unrelated"],
        "comments": [
            valid,
            valid,
            comment("removed", "t3_p", "[removed]"),
            comment("x", "t3_p", "other", link_id="t3_other"),
        ],
    }
    clean = builder.bounded_thread(original, 50)
    assert not clean["selftext"] and not clean["search_results"] and "angles" not in clean
    assert len(clean["comments"]) == 1
    assert [c["id"] for c in clean["comments"][0]["replies"]] == ["b"]
    assert not builder.bounded_thread(original, 1)["comments"][0]["replies"]
    assert len(original["comments"][0]["replies"]) == 2


def test_loss_endpoints_include_unobservable_whole_messages():
    profile = TransportProfile()
    expected = {0: "example", 1: "paired"}
    observed = [
        Observation(post_id=str(p.sequence), comment_id=str(i), packet=p)
        for i, body in expected.items()
        for p in encode_packets(body, i, profile)
    ]
    sweep = loss_sweep(observed, profile, expected, seed=2, trials=3, percentages=(0, 100))
    assert len(sweep) == 6
    for point in sweep:
        assert point.exact_batches == (0 if point.percent else 3)
        assert point.exact_messages == (0 if point.percent else 6)
        assert point.silent_mismatches == 0
    only_first = loss_sweep(observed[:32], profile, expected, seed=2, trials=3, percentages=(0,))
    assert all(point.exact_batches == 0 and point.exact_messages == 3 for point in only_first)


def test_surviving_message_reports_a_missing_companion():
    profile = TransportProfile()
    packets = encode_packets("received", 2, profile, stream_count=2)
    observed = [Observation(post_id="p", comment_id=str(p.sequence), packet=p) for p in packets]
    result = assemble_messages(observed, profile, "plain")
    assert not result["succeeded"]
    assert result["unseen_streams"] == 1
    assert result["messages"][0]["payload"] == "received"


def test_independent_loss_formula_matches_single_block_enumeration():
    module = _script("evaluate_transport_scale")
    profile = TransportProfile(data_bytes=8, parity_bytes=2, sequence_bits=5, fragment_bits=4)
    assert module.recovery_probability(
        profile, 0, 0.5, independent_fragments=False
    ) == pytest.approx(56 / 1024)
    assert module.recovery_probability(profile, 0, 0, independent_fragments=True) == 1
    assert module.recovery_probability(profile, 1, 1, independent_fragments=True) == 0


def test_thread_reuse_excludes_control_own_text_and_counts_each_reply_once():
    def row(body):
        return BehaviorSample(post_id="p", title="title", body=body)

    phrase = "One two three four five six seven eight"
    original = row(f"{phrase}. {phrase}!")
    short = row("Yes")
    generated = [
        row(f"{phrase}? More here."),
        row("YES!"),
        row("One two three four five six seven"),
    ]
    counts = thread_reuse([original, short], generated, [original, short])
    assert counts["generated_exact"] == counts["generated_shared_eight_words"] == 1
    assert counts["historical_exact"] == counts["historical_shared_eight_words"] == 0
    assert counts["generated_at_least_eight_words"] == 1
    repeat = thread_reuse([original, row(phrase.lower()), short, row("yes")], [], [original, short])
    assert repeat["historical_exact"] == repeat["historical_shared_eight_words"] == 1


def test_behavior_summary_separates_account_history_from_matched_replies():
    samples = [
        BehaviorSample(post_id=post, title=title, body=body, created_utc=i * 4)
        for i, (post, title, body) in enumerate(
            (
                ("1", "same topic", "First three words here!"),
                ("1", "same topic", "First three words Here"),
                ("2", "distant topic", "First three words again"),
            )
        )
    ]
    result = behavior_summary(samples)
    assert result["duplicate_texts"] == 1
    assert result["repeated_three_word_starts"] == 2
    assert result["max_replies_per_post"] == 2
    assert result["median_interval_seconds"] == 4
    assert result["post_switch_fraction"] == 0.5
    assert result["median_title_jaccard_on_switch"] == pytest.approx(1 / 3)
    assert "post_switch_fraction" not in behavior_summary(samples, chronological=False)


def test_response_format_only_applies_to_opted_in_generation(monkeypatch, tmp_path):
    runner = _script("run_transport_eval")
    monkeypatch.setenv("LM_STUDIO_URL", runner._LOCAL)
    monkeypatch.setattr(runner.llm, "PROMPTS_LOG_PATH", tmp_path / "turns.jsonl")
    sent = []

    def complete(url, *, json, **kwargs):
        assert url == runner._LOCAL + "/v1/chat/completions"
        sent.append(json)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "choices": [{"message": {"content": '["a", "b", "c"]'}, "finish_reason": "stop"}]
            },
        )

    monkeypatch.setattr(runner.requests, "post", complete)
    for role, flag in (
        ("generate", True),
        ("generate", False),
        ("receive", True),
        ("validate", True),
    ):
        adapter = runner.LocalEvaluationLLM(tmp_path / "calls.jsonl", role, structured_replies=flag)
        adapter.call_llm("unchanged", provider="lm_studio", model="test")
    schema = sent[0]["response_format"]["json_schema"]["schema"]
    assert schema["minItems"] == schema["maxItems"] == 3
    assert all("response_format" not in request for request in sent[1:])
    assert all("reasoning_effort" not in request for request in sent)
    assert [r["max_tokens"] for r in sent] == [520, 520, 64, 64]
    assert all(r["messages"] == [{"role": "user", "content": "unchanged"}] for r in sent)


def _mock_local_completion(runner, monkeypatch, tmp_path, *, answer="1", tokens=0, content=""):
    monkeypatch.setenv("LM_STUDIO_URL", runner._LOCAL)
    monkeypatch.setattr(runner.llm, "PROMPTS_LOG_PATH", tmp_path / "turns.jsonl")
    sent = []

    def complete(url, *, json, **kwargs):
        assert url == runner._LOCAL + "/v1/chat/completions"
        sent.append(json)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "choices": [{"message": {"content": answer, "reasoning_content": content}}],
                "usage": {"completion_tokens_details": {"reasoning_tokens": tokens}},
            },
        )

    monkeypatch.setattr(runner.requests, "post", complete)
    return sent


def test_no_thinking_is_pinned_for_every_role_and_recorded(monkeypatch, tmp_path):
    runner = _script("run_transport_eval")
    sent = _mock_local_completion(runner, monkeypatch, tmp_path)
    argv = ["run", "--run-dir", str(tmp_path), "--model", "offline", "--structured-replies"]
    monkeypatch.setattr(sys, "argv", [*argv, "--no-thinking"])
    args = runner._arguments()
    runner.pin_trial_manifest(args, runner.trial_profile(args), {})
    trial = runner.EvaluationTrial(args, tmp_path)
    for model in (trial.sender.llm, trial.sender.decode_pipeline.llm, trial.receiver.llm):
        assert model.call_llm("same", provider="lm_studio", model="offline") == "1"
    assert [r["reasoning_effort"] for r in sent] == ["none"] * 3
    assert [("response_format" in r) for r in sent] == [True, False, False]
    assert all(r["messages"] == [{"role": "user", "content": "same"}] for r in sent)
    logs = runner._rows(tmp_path / "calls.jsonl")
    assert [r["role"] for r in logs] == ["generate", "validate", "receive"]
    assert all(r["reasoning_tokens"] == 0 and not r["reasoning_detected"] for r in logs)
    monkeypatch.setattr(sys, "argv", argv)
    changed = runner._arguments()
    with pytest.raises(RuntimeError, match="Configuration"):
        runner.pin_trial_manifest(changed, runner.trial_profile(changed), {})


@pytest.mark.parametrize(("tokens", "content"), [(12, ""), (None, "separate field")])
def test_ignored_no_thinking_stops_before_recording_a_lost_reply(
    monkeypatch, tmp_path, tokens, content
):
    runner = _script("run_transport_eval")
    _mock_local_completion(runner, monkeypatch, tmp_path, answer="", tokens=tokens, content=content)
    trial = runner.EvaluationTrial(
        SimpleNamespace(run_dir=tmp_path, until=None, no_thinking=True), tmp_path
    )
    trial.receiver.decode = lambda **kwargs: trial.receiver.llm.call_llm(
        "unchanged", provider="lm_studio", model="offline"
    )
    with pytest.raises(SystemExit, match="reported reasoning"):
        trial.decode(stego_text="text", angles=[{"idx": 1}], strict_mode=True)
    (call,) = runner._rows(tmp_path / "calls.jsonl")
    assert call["reasoning_detected"] and call["reasoning_tokens"] == tokens
    assert "reasoning_content" not in call
    assert not (tmp_path / "reception.jsonl").exists()


@pytest.mark.parametrize(
    ("flag", "error", "reason"),
    [
        (True, "unsupported reasoning_effort", "rejected reasoning_effort"),
        (False, "Model reloaded.", "model reloaded"),
    ],
)
def test_model_reload_or_unsupported_no_thinking_stops_without_another_request(
    monkeypatch, tmp_path, flag, error, reason
):
    runner = _script("run_transport_eval")
    monkeypatch.setenv("LM_STUDIO_URL", runner._LOCAL)

    def incompatible(*args, **kwargs):
        reply = runner.requests.Response()
        reply.status_code = 400
        reply._content = json.dumps({"error": error}).encode()
        return reply

    monkeypatch.setattr(runner.requests, "post", incompatible)
    monkeypatch.setattr(runner.requests, "get", lambda *a, **k: pytest.fail("unexpected request"))
    adapter = runner.LocalEvaluationLLM(tmp_path / "calls.jsonl", "generate", no_thinking=flag)
    with pytest.raises(SystemExit, match=reason):
        adapter.call_llm("same", provider="lm_studio", model="offline")
    (call,) = runner._rows(tmp_path / "calls.jsonl")
    assert not call["success"] and call["http_status"] == 400


def test_unavailable_model_stops_without_consuming_the_remaining_trial(monkeypatch, tmp_path):
    runner = _script("run_transport_eval")
    monkeypatch.setenv("LM_STUDIO_URL", runner._LOCAL)

    def offline(*args, **kwargs):
        raise runner.requests.ConnectionError("offline")

    monkeypatch.setattr(runner.llm.LLMAdapter, "call_llm", offline)
    monkeypatch.setattr(runner.requests, "get", offline)
    adapter = runner.LocalEvaluationLLM(tmp_path / "calls.jsonl", "generate")
    with pytest.raises(SystemExit, match="unavailable"):
        adapter.call_llm("request", provider="lm_studio", model="example")
    assert len(runner._rows(tmp_path / "calls.jsonl")) == 1


def test_interrupted_trial_replays_only_same_phase_and_input(tmp_path):
    module = _script("run_transport_eval")
    args = SimpleNamespace(run_dir=tmp_path, until=None)
    journal = module.TrialJournal(args, tmp_path / "phase.jsonl")
    assert journal.previous("one") is None
    journal.record("one", {"succeeded": False})
    restored = module.TrialJournal(args, journal.path)
    with pytest.raises(RuntimeError, match="Unmatched"):
        restored.check_complete()
    with pytest.raises(RuntimeError, match="inputs changed"):
        restored.previous("wrong")
    assert restored.previous("one")["succeeded"] is False
    assert restored.previous("two") is None
    (tmp_path / "STOP").touch()
    with pytest.raises(SystemExit, match="checkpoint"):
        restored.previous("two")


def test_decoder_exception_is_journaled_not_retried_on_resume(tmp_path):
    module = _script("run_transport_eval")
    args = SimpleNamespace(run_dir=tmp_path, until=None)
    trial = module.EvaluationTrial(args, tmp_path)

    def fail(**kwargs):
        raise DecodeUnexpectedError("error")

    trial.receiver.decode = fail
    inputs = {"stego_text": "hello", "angles": [{"idx": 1}], "strict_mode": True}
    with pytest.raises(DecodeUnexpectedError, match="error"):
        trial.decode(**inputs)
    resumed = module.EvaluationTrial(args, tmp_path)
    resumed.receiver.decode = lambda **kwargs: pytest.fail("unexpected receiver request")
    with pytest.raises(DecodeUnexpectedError, match="Recorded"):
        resumed.decode(**inputs)


@pytest.mark.parametrize("roster", [False, True])
def test_trial_and_analysis_from_public_replies(tmp_path, monkeypatch, roster):
    module = _script("run_transport_eval")
    analyzer = _script("analyze_transport_eval")
    monkeypatch.setenv("WORKFLOW_PAYLOAD_TRANSFORM", "plain")
    monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "post_level_v1")
    source = tmp_path / "source"
    source.mkdir()
    for i in range(16):
        post = {
            "id": str(i),
            "title": "test post",
            "comments": [
                {
                    "id": f"c{j}",
                    "author": "reader",
                    "body": "Hello!",
                    "created_utc": j,
                    "parent_id": f"t3_{i}" if j < 20 else "t1_c0",
                }
                for j in range(63)
            ],
            "angles": [{"tangent": f"Topic {j}"} for j in range(128)],
        }
        (source / f"{i}.json").write_text(json.dumps(post), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_transport_eval",
            "--run-dir",
            str(tmp_path),
            "--angles-dir",
            str(source),
            "--payload-bytes",
            "4",
            "--streams",
            "2",
            "--data-bytes",
            "12",
            "--parity-bytes",
            "4",
            "--model",
            "offline",
            "--loss-trials",
            "2",
            *(["--roster-slot-bits", "0", "--max-frames-per-post", "1"] if roster else []),
        ],
    )
    args = module._arguments()
    profile = module.trial_profile(args)
    with pytest.raises(ValueError, match="same topic list"):
        module.load_trial_posts(args, profile)
    args.allow_reused_angles = True  # Deliberately identical fake lists in this fixture.
    posts, hashes = module.load_trial_posts(args, profile)
    module.pin_trial_manifest(args, profile, hashes)

    def encode(self, bits, post, **kwargs):
        selected = augment_post_with_selection_bits(bits, post)["angleEmbedding"]["selectedAngle"]
        return {"stego_text": selected["tangent"], "succeeded": True, "retry_count": 0}

    def decode(self, stego_text, angles, **kwargs):
        return next(i for i, row in enumerate(angles) if row["tangent"] == stego_text)

    monkeypatch.setattr(module.StegoPipeline, "encode_binary_selection_bits", encode)
    monkeypatch.setattr(module.DecodePipeline, "decode", decode)
    module.evaluate_sample(args, posts, profile, 0)
    directory = tmp_path / "sample-0000"
    report = analyzer.analyze_sample(
        directory, source, analyzer.read_json(tmp_path / "manifest.json"), 2
    )
    assert report["exact_messages"] == 2
    assert report["frames"]["correct"] == 32
    assert report["behavior"]["generated"]["replies"] == 32
    assert report["behavior"]["matched_post_and_root_status"]["replies"] == 32
    assert len(report["loss"]) == 21
    replies = analyzer.read_json(directory / "public_replies.json")["replies"]
    assert all(
        not {"sequence", "stream_id", "sender_audit", "bits"}.intersection(c) for c in replies
    )
    _check_public_receiver(directory, source, tmp_path, monkeypatch)
    (source / "0.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="snapshot changed"):
        analyzer.analyze_sample(
            directory, source, analyzer.read_json(tmp_path / "manifest.json"), 2
        )


def _check_public_receiver(sample, source, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = _script("redeliver_transport")
    destination = tmp_path / "redelivery"
    destination.mkdir()
    args = SimpleNamespace(
        angles_dir=source,
        run_dir=destination,
        model="offline",
        drop_posts=4,
        seed=3,
        omit_sources=True,
        sender="sender",
        until=None,
        public_replies=sample / "public_replies.json",
    )
    data = json.loads(args.public_replies.read_bytes())
    assert set(data) == {"snapshots", "snapshot_ids", "angle_limit", "profile", "replies"}
    feed, dropped = module._feed(args, data)
    assert len(feed) == 12 and len(dropped) == 4
    with pytest.raises(ValueError, match="snapshot ID index"):
        module._feed(args, {**data, "snapshot_ids": {}})
    load = module._source

    def visible_only(directory, name, *rest):
        assert data["snapshot_ids"][name] not in dropped
        return load(directory, name, *rest)

    monkeypatch.setattr(module, "_source", visible_only)
    module._run(args)
    monkeypatch.setattr(module, "_source", load)
    result = json.loads((destination / "receiver.json").read_bytes())
    assert result["succeeded"] and result["observed_replies"] == 24
    expected = json.loads((sample / "result.json").read_bytes())["expected"]
    for key, text in expected.items():
        assert (destination / f"recovered-{key}.txt").read_bytes() == text.encode()
    args.seed += 1
    with pytest.raises(ValueError, match="Inputs changed"):
        module._run(args)
