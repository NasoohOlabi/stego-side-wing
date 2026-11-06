"""Resume, skip, and write-path guards for the Wren labeling CLI."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from services.wren_experiment import dump_jsonl, load_jsonl
from services.wren_labeling import (
    ALLOWED_WRITE_NAMES,
    NEVER_WRITE_NAMES,
    LabelField,
    WrenLabelingSession,
    WrenLabelSchemaError,
    WrenLabelWriteError,
    apply_answers,
    assert_writable_label_path,
    is_complete,
    packet_catalog,
    parse_field_input,
    resolve_label_path,
    resolve_packet,
    save_labels,
)

REPO = Path(__file__).resolve().parents[2]
PARENT_FIT = REPO / "docs/reports/project-wren/parent_fit_audit"
RHETORICAL = REPO / "docs/reports/project-wren/rhetorical_audit"
W2 = REPO / "docs/reports/project-wren/w2_annotation"
W4 = REPO / "docs/reports/project-wren/w4_annotation"
_BOOLS = ("emotional_opening", "broad_conclusion", "parent_response", "supported_specificity")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(dump_jsonl(rows), encoding="utf-8")


def _empty_rhetorical(item_id: str, annotator: str) -> dict:
    row = {"item_id": item_id}
    for name in _BOOLS:
        row[name] = None
    row["conversational_act"] = None
    row["annotator_id"] = annotator
    row["blind"] = True
    return row


def _parent_packet(tmp_path: Path) -> Path:
    packet = tmp_path / "parent_fit_audit"
    packet.mkdir()
    _write_jsonl(
        packet / "cards.jsonl",
        [
            {
                "audit_id": "wren3-aaaaaaa",
                "title": "Post A",
                "post_body": "Body A",
                "parent": "Parent A",
                "subject": "subj",
                "relation": "rel",
                "cue": "cue",
                "tangent": "tan",
                "lex_post": 0.1,
                "lex_parent": 0.0,
            },
            {
                "audit_id": "wren3-bbbbbbb",
                "title": "Post B",
                "post_body": "Body B",
                "parent": "Parent B",
                "subject": "subj",
                "relation": "rel",
                "cue": "cue",
                "tangent": "tan",
                "lex_post": 0.2,
                "lex_parent": 0.1,
            },
        ],
    )
    _write_jsonl(
        packet / "nasouh_labels.jsonl",
        [
            {
                "audit_id": "wren3-aaaaaaa",
                "post_relevant": None,
                "parent_relevant": None,
                "ordinary_reply_expressible": None,
                "annotator_id": "nasouh",
                "blind": True,
            },
            {
                "audit_id": "wren3-bbbbbbb",
                "post_relevant": None,
                "parent_relevant": None,
                "ordinary_reply_expressible": None,
                "annotator_id": "nasouh",
                "blind": True,
            },
        ],
    )
    _write_jsonl(
        packet / "labels.jsonl",
        [
            {
                "audit_id": "wren3-aaaaaaa",
                "post_relevant": True,
                "parent_relevant": True,
                "ordinary_reply_expressible": True,
                "annotator_id": "a1",
                "blind": True,
            }
        ],
    )
    (packet / "sealed_key.jsonl").write_text(
        json.dumps({"audit_id": "wren3-aaaaaaa", "secret_token": "LEAKME", "j1_detected": True})
        + "\n",
        encoding="utf-8",
    )
    return packet


def _w2_packet(tmp_path: Path) -> Path:
    packet = tmp_path / "w2_annotation"
    packet.mkdir()
    items = [
        {
            "item_id": "item-one",
            "post_title": "Title one",
            "parent_body": "Parent one",
            "comment_text": "Comment one",
        },
        {
            "item_id": "item-two",
            "post_title": "Title two",
            "parent_body": "Parent two",
            "comment_text": "Comment two",
        },
    ]
    _write_jsonl(packet / "items.jsonl", items)
    _write_jsonl(
        packet / "nasouh_labels.jsonl",
        [_empty_rhetorical("item-one", "nasouh"), _empty_rhetorical("item-two", "nasouh")],
    )
    _write_jsonl(
        packet / "annotator2_labels.jsonl",
        [_empty_rhetorical("item-one", "annotator2"), _empty_rhetorical("item-two", "annotator2")],
    )
    (packet / "sealed_key.jsonl").write_text(
        json.dumps({"item_id": "item-one", "secret_token": "LEAKME", "treatment": "original"}) + "\n",
        encoding="utf-8",
    )
    (packet / "adjudicated_labels.jsonl").write_text("", encoding="utf-8")
    return packet


def _load_cli():
    import importlib.util

    path = REPO / "scripts" / "label_wren_packets.py"
    spec = importlib.util.spec_from_file_location("label_wren_packets", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _session(
    spec_name: str,
    packet: Path,
    answers: list[str],
    captured: list[str],
    annotator: str = "nasouh",
):
    queue = list(answers)

    def read_line(_prompt: str) -> str:
        if not queue:
            raise EOFError
        return queue.pop(0)

    session = WrenLabelingSession(
        resolve_packet(spec_name),
        packet,
        annotator,
        read_line=read_line,
        write=captured.append,
    )
    return session.run(), captured, queue


def _null_fields(path: Path, fields: tuple[str, ...]) -> bool:
    rows = load_jsonl(path)
    return bool(rows) and all(all(row.get(name) is None for name in fields) for row in rows)


def test_write_path_refuses_a1_and_sealed_key(tmp_path: Path) -> None:
    spec = resolve_packet("parent_fit")
    packet = _parent_packet(tmp_path)
    allowed = resolve_label_path(spec, "nasouh", packet)
    assert allowed.name == "nasouh_labels.jsonl"
    with pytest.raises(WrenLabelWriteError):
        assert_writable_label_path(packet / "labels.jsonl")
    with pytest.raises(WrenLabelWriteError):
        assert_writable_label_path(packet / "sealed_key.jsonl")
    with pytest.raises(WrenLabelWriteError):
        save_labels(packet / "labels.jsonl", [{"audit_id": "x"}])
    with pytest.raises(WrenLabelWriteError):
        save_labels(packet / "sealed_key.jsonl", [{"audit_id": "x"}])
    with pytest.raises(WrenLabelWriteError):
        WrenLabelingSession(
            spec,
            packet,
            "annotator2",
            read_line=lambda _prompt: "q",
            write=lambda _text: None,
        )
    assert ALLOWED_WRITE_NAMES.isdisjoint(NEVER_WRITE_NAMES)


def test_specs_never_target_sealed_or_a1() -> None:
    for spec in packet_catalog().values():
        assert spec.items_file in {"cards.jsonl", "items.jsonl"}
        assert spec.items_file != "sealed_key.jsonl"
        for filename in spec.annotators.values():
            assert filename in ALLOWED_WRITE_NAMES
            assert filename != "labels.jsonl"


def test_parent_fit_save_does_not_clobber_a1_or_key(tmp_path: Path) -> None:
    packet = _parent_packet(tmp_path)
    a1_hash = _sha(packet / "labels.jsonl")
    key_hash = _sha(packet / "sealed_key.jsonl")
    captured: list[str] = []
    rc, captured, _queue = _session("parent_fit", packet, ["y", "n", "n", "q"], captured)
    assert rc == 0
    assert _sha(packet / "labels.jsonl") == a1_hash
    assert _sha(packet / "sealed_key.jsonl") == key_hash
    assert "LEAKME" not in "".join(captured)
    nasouh = load_jsonl(packet / "nasouh_labels.jsonl")
    assert nasouh[0]["post_relevant"] is True
    assert nasouh[0]["parent_relevant"] is False
    assert nasouh[0]["ordinary_reply_expressible"] is False
    assert nasouh[0]["annotator_id"] == "nasouh"
    assert nasouh[1]["post_relevant"] is None


def test_resume_skips_already_labeled_ids(tmp_path: Path) -> None:
    packet = _parent_packet(tmp_path)
    rows = load_jsonl(packet / "nasouh_labels.jsonl")
    rows[0] = apply_answers(
        rows[0],
        {"post_relevant": True, "parent_relevant": False, "ordinary_reply_expressible": True},
    )
    save_labels(packet / "nasouh_labels.jsonl", rows)
    captured: list[str] = []
    _session("parent_fit", packet, ["n", "n", "n"], captured)
    output = "".join(captured)
    assert "wren3-aaaaaaa" not in output
    assert "wren3-bbbbbbb" in output
    nasouh = load_jsonl(packet / "nasouh_labels.jsonl")
    assert nasouh[0]["post_relevant"] is True
    assert nasouh[1]["post_relevant"] is False


def test_skip_leaves_nulls_and_continues(tmp_path: Path) -> None:
    packet = _parent_packet(tmp_path)
    captured: list[str] = []
    _session("parent_fit", packet, ["s", "y", "y", "n"], captured)
    nasouh = load_jsonl(packet / "nasouh_labels.jsonl")
    assert nasouh[0]["post_relevant"] is None
    assert nasouh[1]["post_relevant"] is True
    assert nasouh[1]["ordinary_reply_expressible"] is False


def test_w2_annotator2_does_not_write_nasouh(tmp_path: Path) -> None:
    packet = _w2_packet(tmp_path)
    nasouh_hash = _sha(packet / "nasouh_labels.jsonl")
    key_hash = _sha(packet / "sealed_key.jsonl")
    captured: list[str] = []
    answers = ["y", "n", "y", "n", "statement", "q"]
    _session("w2", packet, answers, captured, annotator="annotator2")
    assert _sha(packet / "nasouh_labels.jsonl") == nasouh_hash
    assert _sha(packet / "sealed_key.jsonl") == key_hash
    assert (packet / "adjudicated_labels.jsonl").read_text(encoding="utf-8") == ""
    second = load_jsonl(packet / "annotator2_labels.jsonl")
    assert second[0]["conversational_act"] == "statement"
    assert second[0]["annotator_id"] == "annotator2"
    assert second[1]["conversational_act"] is None
    assert "LEAKME" not in "".join(captured)


def test_w2_nasouh_does_not_write_annotator2(tmp_path: Path) -> None:
    packet = _w2_packet(tmp_path)
    other_hash = _sha(packet / "annotator2_labels.jsonl")
    captured: list[str] = []
    _session("w2", packet, ["n", "n", "n", "n", "joke", "q"], captured)
    assert _sha(packet / "annotator2_labels.jsonl") == other_hash
    nasouh = load_jsonl(packet / "nasouh_labels.jsonl")
    assert nasouh[0]["conversational_act"] == "joke"


def test_parse_enum_and_bool_keys() -> None:
    act = LabelField(
        name="conversational_act", kind="enum", choices=("statement", "question", "joke")
    )
    assert parse_field_input("y", LabelField(name="post_relevant", kind="bool")).value is True
    assert parse_field_input("n", LabelField(name="post_relevant", kind="bool")).value is False
    assert parse_field_input("q", act).action == "quit"
    assert parse_field_input("s", act).action == "skip"
    assert parse_field_input("statement", act).value == "statement"
    assert parse_field_input("jo", act).value == "joke"
    assert parse_field_input("nope", act).action == "invalid"


def test_apply_answers_rejects_unknown_field() -> None:
    row = {"audit_id": "x", "post_relevant": None}
    with pytest.raises(WrenLabelSchemaError):
        apply_answers(row, {"not_a_field": True})
    assert is_complete(row, (LabelField(name="post_relevant", kind="bool"),)) is False


def test_cli_main_quit_does_not_touch_a1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    packet = _parent_packet(tmp_path)
    a1_hash = _sha(packet / "labels.jsonl")
    monkeypatch.setattr("builtins.input", lambda _prompt: "q")
    module = _load_cli()
    assert module.main(["parent_fit", "--packet-dir", str(packet)]) == 0
    assert _sha(packet / "labels.jsonl") == a1_hash
    nasouh = load_jsonl(packet / "nasouh_labels.jsonl")
    assert nasouh[0]["post_relevant"] is None


def test_disk_packets_remain_unlabeled() -> None:
    parent_fields = ("post_relevant", "parent_relevant", "ordinary_reply_expressible")
    rhetorical_fields = (*_BOOLS, "conversational_act")
    assert len(load_jsonl(PARENT_FIT / "nasouh_labels.jsonl")) == 80
    assert len(load_jsonl(RHETORICAL / "nasouh_labels.jsonl")) == 188
    assert len(load_jsonl(W2 / "nasouh_labels.jsonl")) == 96
    assert len(load_jsonl(W4 / "nasouh_labels.jsonl")) == 76
    assert _null_fields(PARENT_FIT / "nasouh_labels.jsonl", parent_fields)
    assert _null_fields(RHETORICAL / "nasouh_labels.jsonl", rhetorical_fields)
    assert _null_fields(W2 / "nasouh_labels.jsonl", rhetorical_fields)
    assert _null_fields(W2 / "annotator2_labels.jsonl", rhetorical_fields)
    assert _null_fields(W4 / "nasouh_labels.jsonl", rhetorical_fields)
    assert (W2 / "adjudicated_labels.jsonl").read_text(encoding="utf-8").strip() == ""
    a1 = load_jsonl(PARENT_FIT / "labels.jsonl")
    assert a1 and a1[0]["annotator_id"] == "a1"
    assert all(row.get("post_relevant") is not None for row in a1)
