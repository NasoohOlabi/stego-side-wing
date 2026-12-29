"""Blinded supplemental scoring has no provider dependencies and fails on unmatched answers."""

import hashlib
import json
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import audit_transport_supplement as audit
import transport_batch_answers as batch


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _group(root, raw, *, group="test-00", items=None):
    directory = root / "luna" / group
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "q01": {"type": "integer", "enum": [1, 2]},
            "q02": {"type": "integer", "enum": [2, 3]},
        },
        "required": ["q01", "q02"],
    }
    receipt = {
        "exit_code": 0,
        "events": ["turn.completed"],
        "items": items or ["agent_message"],
        "model": batch.MODEL,
        "effort": "high",
        "prompt_hash": "a" * 64,
        "response_hash": hashlib.sha256(raw).hexdigest(),
    }
    manifest = {
        "keys": [{"options": [1, 2]}, {"options": [2, 3]}],
        "prompt_hash": "a" * 64,
        "schema_hash": hashlib.sha256(
            json.dumps(schema, separators=(",", ":"), sort_keys=True).encode()
        ).hexdigest(),
    }
    _write(directory / "receipt.json", receipt)
    _write(directory / "response.schema.json", schema)
    _write(root / "luna-keys" / f"{group}.json", manifest)
    (directory / "final.txt").write_bytes(raw)
    return directory


def test_recover_by_label_even_if_answers_are_returned_out_of_order(tmp_path):
    directory = _group(tmp_path, b'{"q02":3,"q01":1}')
    found = batch.complete_groups(tmp_path, "test", 2, 16)
    assert [r.value for r in found[0]] == [1, 3]
    with pytest.raises(ValueError, match="number of questions"):
        batch.complete_groups(tmp_path, "test", 1, 16)
    (directory / "final.txt").write_bytes(b'{"q02":2,"q01":1}')
    with pytest.raises(ValueError, match="Changed inputs"):
        batch.answers(tmp_path, "test-00")


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b'{"q01":1,"q01":2,"q02":2}', "Duplicate JSON"),
        (b'{"q01":1,"q02":1}', "outside"),
        (b'{"q01":true,"q02":3}', "outside"),
        (b'{"q01":1.0,"q02":3}', "outside"),
        (b'{"q01":"1","q02":2}', "outside"),
        (b'{"q02":2}', "question labels"),
        (b'{"q01":1,"q02":3,"q03":3}', "question labels"),
    ],
)
def test_reject_ambiguous_or_unoffered_answers(tmp_path, raw, reason):
    _group(tmp_path, raw)
    with pytest.raises(ValueError, match=reason):
        batch.answers(tmp_path, "test-00")


def test_reject_unexpected_tool_or_changed_join(tmp_path):
    _group(tmp_path, b'{"q02":2,"q01":1}', items=["agent_message", "command_execution"])
    with pytest.raises(ValueError, match="tool"):
        batch.answers(tmp_path, "test-00")
    _group(tmp_path, b'{"q02":2,"q01":1}')
    path = tmp_path / "luna-keys/test-00.json"
    changed = json.loads(path.read_bytes())
    changed["keys"][0]["options"].append(3)
    _write(path, changed)
    with pytest.raises(ValueError, match="schema"):
        batch.answers(tmp_path, "test-00")


def _review(count=7):
    pairs = [{"pair_id": f"id-{i}", "post_id": f"p{i}", "batch": "b"} for i in range(count)]
    sides = ["generated", "historical"] * ((count + 1) // 2)
    random.Random(f"luna/writing/{audit.SEED}/side").shuffle(sides)

    def complete(_root, prefix, n, _size):
        assert n == count
        metric = prefix.removeprefix("writing-")[:-2].replace("-", "_")
        pairwise = metric == "human_likeness"
        responses = []
        for i, pair in enumerate(pairs):
            generated = (sides[i] == "generated") != prefix.endswith("-1")
            key = {
                "pair_id": pair["pair_id"],
                "batch": "b",
                "arm": "generated" if generated else "historical",
                "other": "historical" if generated else "generated",
                "metric": metric,
                "options": ["A", "B", "tie"] if pairwise else [1, 2, 3, 4, 5],
            }
            choice = ("A" if generated else "B") if pairwise else (5 if generated else 2)
            responses.append(batch.Answer(metadata=key, value=choice))
        return [list(reversed(responses))]

    return {"pairs": pairs}, complete


def test_independent_join_resolves_both_orders(tmp_path, monkeypatch):
    slate, complete = _review()
    monkeypatch.setattr(audit, "complete_groups", complete)
    records = audit.writing_records(tmp_path, slate)
    assert len(records) == 42
    for v in records:
        if v["metric"] == "human_likeness":
            assert v["value"] == "generated"
        else:
            assert v["value"] == (5 if v["arm"] == "generated" else 2)


@pytest.mark.parametrize(("damage", "match"), [("arm", "orientation"), ("pair", "duplicate")])
def test_bad_pair_join_fails_closed(tmp_path, monkeypatch, damage, match):
    slate, complete = _review()

    def altered(*args):
        (responses,) = complete(*args)
        if damage == "arm":
            responses[0].metadata["arm"] = responses[0].metadata["other"]
        else:
            responses[0] = responses[1]
        return [responses]

    monkeypatch.setattr(audit, "complete_groups", altered)
    with pytest.raises(ValueError, match=match):
        audit.writing_records(tmp_path, slate)
