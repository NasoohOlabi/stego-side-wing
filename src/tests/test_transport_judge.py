"""The local evaluation slate never reveals which reply came from the sender."""

import importlib
import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.evaluation_template import render_evaluation_template


@pytest.fixture
def judge(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("judge_transport_eval")


def test_render_stock_json_and_custom_templates(judge):
    for metric, file in judge.TEMPLATES.items():
        fields = {
            "thread_context": "literal {candidate_a} and {candidate} in the original",
            "candidate_a": "reply one",
            "candidate_b": "reply two",
            "candidate": "reply three",
        }
        rendered = render_evaluation_template(file.read_text(encoding="utf-8"), fields)
        assert fields["thread_context"] in rendered
        if metric == "human_likeness":
            assert "reply one" in rendered and "reply two" in rendered
            assert '{"winner":' in rendered
        else:
            assert "reply three" in rendered and '{"score":' in rendered
    assert render_evaluation_template('{{"number": {v:02d}}}', {"v": 3}) == '{"number": 03}'
    with pytest.raises(KeyError):
        render_evaluation_template("{missing}", {})


def test_control_is_a_sibling_without_replacement(judge):
    def comment(key, parent, body):
        return {"id": key, "body": body, "parent_id": parent, "author": "history"}

    post = {
        "id": "p",
        "title": "Title",
        "comments": [
            comment("x", "t3_p", "Parent"),
            comment("y", "t1_x", "Matched"),
            comment("z", "t1_x", "[deleted]"),
            comment("r", "t1_y", "Different parent"),
        ],
    }
    replies = [comment("a", "x", "Draft a"), comment("b", "x", "Draft b")]
    paired = judge._pairs(post, replies, random.Random(12))
    assert len(paired) == 1
    assert paired[0].historical == "Matched"
    assert paired[0].thread_context == "Title\n\nParent"
    templates = {k: file.read_text(encoding="utf-8") for k, file in judge.TEMPLATES.items()}
    tasks = judge.pair_tasks(paired[0], templates)
    assert len(tasks) == 6
    compared = [t for t in tasks if t["metric"] == "human_likeness"]
    assert {t["arm"] for t in compared} == {"historical", "generated"}
    for task in compared:
        assert "Candidate A:\n" + getattr(paired[0], task["arm"]) in task["prompt"]
        assert task["pair_id"] not in task["prompt"] and task["arm"] not in task["prompt"]


def test_one_fenced_json_object_only(judge):
    raw = '```json\n{"score": 4, "winner": "B"}\n```'
    assert judge.pointwise.parse_result(raw)["score"] == 4
    labels = {"method_a": "generated", "method_b": "historical"}
    assert judge.pairwise.parse_result(raw, labels)["winning_method"] == "historical"
    assert judge.pairwise.parse_result('{"winner":["A"]}', labels)["winner"] is None
    for invalid in ("extra " + raw, raw + raw, raw + " trailing", "[]", '{"score": true}'):
        assert judge.pointwise.parse_result(invalid)["score"] is None


def test_preference_counts_valid_both_orders_and_position_changes(judge):
    rows = []
    for i, labels in enumerate(
        [
            ("generated", "generated"),
            ("generated", "historical"),
            ("historical", None),
            ("tie", "tie"),
        ]
    ):
        for arm, value in zip(("generated", "historical"), labels, strict=True):
            rows.append({"pair_id": str(i), "metric": "human_likeness", "arm": arm, "value": value})
    summary = judge.paired_summary(rows, "human_likeness")
    assert summary == {
        "pairs": 4,
        "valid_pairs": 3,
        "both_orders": {"order_sensitive": 1, "tie": 1, "generated": 1},
    }


def test_judging_replays_unchanged_scores_and_invalid_answers(judge, tmp_path, monkeypatch):
    pair = judge.Pair(
        pair_id="1", post_id="p", thread_context="topic", generated="a", historical="b"
    )
    args = SimpleNamespace(
        run_dir=tmp_path,
        sample_dir=tmp_path,
        angles_dir=tmp_path,
        model="test",
        seed=42,
        max_pairs=1,
        rescore=False,
        until=None,
    )
    monkeypatch.setattr(judge, "_slate", lambda *args: [pair])
    answers = iter(['{"score": 4, "winner":"A"}'] * 5 + ["bad format"])
    monkeypatch.setattr(judge.LocalEvaluationLLM, "call_llm", lambda *args, **kwargs: next(answers))
    judge._run(args)
    judge._run(args)
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["invalid_answers"] == 1
    assert len((tmp_path / "judgments.jsonl").read_text(encoding="utf-8").splitlines()) == 6
