"""Archive replay must never merge two occurrences of identical public text."""

import sys
from pathlib import Path

import pytest

from workflows.errors import DecodeUnexpectedError
from workflows.pipelines.transport import Observation
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.transport_codec import TransportProfile, encode_packets

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import audit_transport_large_reader as large
import audit_transport_supplement as audit
import replay_transport_alternate_loss as alternate
import replay_transport_followups as loss


def test_occurrences_preserve_both_answers_even_if_identical_text():
    case = {
        "stego_text": "Repeated description",
        "angles": [{"tangent": "a"}, {"tangent": "b"}],
        "strict_mode": True,
    }
    key = stable_hash([case["stego_text"], case["angles"], True])
    reader = large.OrderedReader(
        [{"key": key, "index": 1}, {"key": key, "index": 0}, {"key": key, "decoder_error": True}]
    )
    with pytest.raises(ValueError, match="Different input"):
        reader(**{**case, "stego_text": "New text"})
    with pytest.raises(ValueError, match="Unexpected"):
        reader(**{**case, "strict_mode": False})
    assert reader(**case) == 1
    assert reader(**case) == 0
    with pytest.raises(DecodeUnexpectedError):
        reader(**case)
    with pytest.raises(ValueError, match="Unexpected"):
        reader(**case)


def test_grouping_keeps_every_reply_with_its_source_and_covers_all_questions():
    source = [{"post_id": f"p{i}"} for i in range(34) for _ in range(1 + i % 4)]
    groups = large.question_groups(source)
    assert groups == large.question_groups(source)
    assert len(groups) == 3
    assert sorted(i for group in groups for i in group) == list(range(len(source)))
    posts = [{source[i]["post_id"] for i in group} for group in groups]
    assert [len(p) for p in posts] == [16, 16, 2]
    assert len(set.union(*posts)) == 34


def test_explain_split_bytes_after_reception_without_using_sender_metadata():
    expected = {0: "payload1", 1: "payload2"}
    rows = [
        Observation(post_id="public", comment_id=str(i), packet=p)
        for i, body in expected.items()
        for p in encode_packets(body, i, audit.PROFILE, stream_count=2)
    ]
    # One missing half, one missing whole and one conflicting half erase three bytes.
    # A repeated matching half is harmless. One wrong half spoils one complete byte.
    for i in [0, 2, 3]:
        rows[i].packet = None
    rows.append(rows[4])
    for i in [6, 8]:
        part = rows[i].packet
        different = part.model_copy(update={"value": part.value ^ 1})
        if i == 6:
            rows.append(rows[i].model_copy(update={"packet": different}))
        else:
            rows[i].packet = different
    assert audit.byte_accounting(rows, expected, [0, 1]) == {
        "erased_bytes": 3,
        "wrong_bytes": 1,
        "inside": 2,
    }
    with pytest.raises(ValueError, match="within the correction"):
        audit.byte_accounting(rows, expected, [0])
    for seq in range(10, 26, 2):
        rows[seq].packet = None
    detail = audit.byte_accounting(rows, expected, [1])
    assert detail["excess_errors"] == 1 and detail["inside"] == 1
    rows[26].packet = rows[28].packet = None
    assert audit.byte_accounting(rows, expected, [1])["too_few_complete_bytes"] == 1


def test_reader_summary_counts_gains_and_losses_on_the_same_files():
    def item(ids):
        return {
            "matched": ids,
            "complete": len(ids) == 2,
            "correct": len(ids),
            "released": len(ids),
            "wrong": 0,
            "valid": 1,
            "observed": 1,
        }

    rows = [
        {
            "coverage": {},
            "local": item(x),
            "luna": item(y),
            "byte_accounting": {"local": {}, "luna": {}},
        }
        for x, y in [([0], [1]), ([0, 1], [0]), ([], [0, 1])]
    ]
    assert audit.original_counts(rows)["paired"] == {
        "pairs_lost": 1,
        "pairs_gained": 1,
        "files_gained": 3,
        "files_lost": 2,
    }


@pytest.mark.parametrize("kind", ["reply", "post", "burst"])
def test_alternate_loss_preserves_locations_and_assignment(kind):
    profile = TransportProfile(data_bytes=16, parity_bytes=4, addressing="roster")
    expected = {0: "first", 1: "second"}
    rows = [
        Observation(post_id=f"p{q.sequence // 2}", comment_id=f"source-{i}-{q.sequence}", packet=q)
        for i, body in expected.items()
        for q in encode_packets(body, i, profile, stream_count=2)
    ]
    before = loss.Archive(name="trial", profile=profile, expected=expected, observed=rows)
    revised = [r.model_copy(update={"comment_id": f"visible-{i}"}) for i, r in enumerate(rows)]
    revised[7] = revised[7].model_copy(update={"packet": None, "error": "invalid_packet"})
    after = alternate.aligned(before, revised)
    assert before.observed[7].packet is not None
    assert after.observed[7].packet is None
    for left, right in zip(
        loss.survivors(before, kind, 15, 8), loss.survivors(after, kind, 15, 8), strict=True
    ):
        assert [rows.index(r) for r in left] == [revised.index(r) for r in right]
    with pytest.raises(ValueError, match="different public posts"):
        alternate.aligned(before, revised[::-1])
    with pytest.raises(ValueError, match="match both assigned files"):
        alternate.aligned(before, [r.model_copy(update={"packet": None}) for r in revised])
