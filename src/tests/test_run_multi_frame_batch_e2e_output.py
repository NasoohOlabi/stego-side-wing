"""Frame output rows must match the Artifact Explorer single-frame contract."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace


def _load_module():
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "run_multi_frame_batch_e2e.py"
    spec = importlib.util.spec_from_file_location("run_multi_frame_batch_e2e", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frame_output_rows_include_angle_embedding_and_search_context() -> None:
    module = _load_module()
    post = {
        "id": "abc123",
        "title": "Example",
        "author": "op",
        "selftext": "body",
        "permalink": "/r/news/comments/abc123/example/",
        "url": "https://example.test/story",
        "search_results": ["research snippet one", "research snippet two"],
        "comments": [
            {
                "id": "c1",
                "body": "parent comment",
                "author": "u1",
                "replies": [],
            }
        ],
        "angles": [
            {
                "category": "food",
                "source_quote": "quote",
                "tangent": "talk about dyes",
                "idx": 0,
            }
        ],
    }
    frame = {
        "parent_id": "c1",
        "parent_recoverable_width": 3,
        "tangent_recoverable_width": 2,
        "context_dictionary_id": "dict-1",
        "tangent_hash": "th",
        "selected_angle_index": 0,
        "stego_text": "cover text",
        "sender_audit": {"selected_angle_index": 0},
        "embedding_plan": {
            "commentEmbedding": {
                "bitsUsed": "010",
                "bitsCount": 3,
                "recoverableBitsCount": 3,
            },
            "angleEmbedding": {
                "bitsUsed": "0",
                "bitsCount": 1,
                "selectedAngle": {
                    "category": "food",
                    "source_quote": "quote",
                    "tangent": "talk about dyes",
                    "idx": 0,
                },
                "remainingAngles": [],
                "totalAnglesSelectedFirst": [
                    {
                        "category": "food",
                        "source_quote": "quote",
                        "tangent": "talk about dyes",
                        "idx": 0,
                    }
                ],
                "TangentsDB": [
                    {
                        "category": "food",
                        "source_quote": "quote",
                        "tangent": "talk about dyes",
                        "idx": 0,
                    }
                ],
            },
        },
    }

    rows = module._frame_output_rows(frame, post, payload="secret", frame_bits=5)
    assert len(rows) == 1
    item = rows[0]
    assert item["post"]["url"] == "https://example.test/story"
    assert item["post"]["search_results"] == ["research snippet one", "research snippet two"]
    angle_embedding = item["embedding"]["angleEmbedding"]
    assert len(angle_embedding["totalAnglesSelectedFirst"]) == 1
    assert angle_embedding["selectedAngle"]["idx"] == 0
    assert item["embedding"]["commentEmbedding"]["bitsUsed"] == "010"
    assert item["embedding"]["commentEmbedding"]["bitsCount"] == 5
    assert item["embedding"]["multiFrame"]["selectedAngleIndex"] == 0


def test_context_block_emits_empty_search_results_when_present() -> None:
    module = _load_module()
    block = module._context_block(
        {
            "id": "x",
            "title": "t",
            "author": "a",
            "selftext": "",
            "permalink": "/r/x/",
            "url": "https://example.test",
            "search_results": [],
        }
    )
    assert block["url"] == "https://example.test"
    assert block["search_results"] == []


def test_dictionary_payload_source_preserves_exact_excerpt():
    module = _load_module()
    text = "Meet  me at 12:30!\nPlease bring the café receipt."
    payload = module._sample_payload(
        [{"selftext": text}],
        0,
        SimpleNamespace(payload=None, payload_source="dictionary"),
    )
    assert text.startswith(payload)
    assert "  " in payload and "12:30!" in payload


def test_public_inputs_exclude_sender_private_bits(tmp_path):
    module = _load_module()
    encoded = {
        "posts": [{"id": "post", "comments": [{"body": "ordinary reply"}]}],
        "sender_user_id": "sender",
        "ordered_frame_refs": [],
        "payload_transform": "plain",
        "prepared_payload": {"payload_bits": "secret-bits"},
        "frames": [{"sender_audit": {"selected_angle_index": 1}}],
    }
    module._save_sample_inputs(encoded, tmp_path, 0)
    public = (tmp_path / "public" / "sample_0000.json").read_text(encoding="utf-8")
    private = (tmp_path / "sender_private" / "sample_0000.json").read_text(encoding="utf-8")
    assert "secret-bits" not in public and "sender_audit" not in public
    assert "secret-bits" in private


def test_failed_receiver_recovery_does_not_count_as_sample_success(tmp_path):
    module = _load_module()
    sender = SimpleNamespace(
        encode_payload_frames=lambda *args, **kwargs: {
            "succeeded": True,
            "frames": [],
            "posts": [],
            "ordered_frame_refs": [],
            "payload_transform": "plain",
        }
    )
    receiver = SimpleNamespace(
        run_multi_frame=lambda *args, **kwargs: {
            "succeeded": False,
            "payload": None,
            "error": "decode failed",
        }
    )
    output = tmp_path / "output-results"
    output.mkdir()
    record = module._run_sample(
        sender,
        receiver,
        [{"id": "post"}],
        SimpleNamespace(
            payload="hi",
            max_frames_per_post=3,
            max_retries=0,
            ranked_validation=True,
            strict_decode=True,
            skip_receiver_decode=False,
        ),
        0,
        output,
    )
    assert record["succeeded"] is False
    assert record["decode"]["payload_match"] is False
