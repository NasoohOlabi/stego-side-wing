"""Lossless OPPRESSION pointers, legacy compatibility, and malformed streams."""

import random

import pytest

from workflows.utils import oppression_codec
from workflows.utils.oppression_codec import (
    decode_node_pointers,
    encode_node_pointers,
)
from workflows.utils.stego_codec import (
    _compress_payload_legacy,
    build_shared_payload_dictionary,
    compress_payload,
    decompress_after_embed_prefix,
    encode_int,
    unprotect_payload,
)


@pytest.mark.parametrize(
    "payload",
    [
        "Meet me at 12:30!",
        "مرحبا  بالعالم! ١٢٣\nNext line.",
        "\tA\r\nB  ",
        "emoji 🐈‍⬛ and café",
        "",
        "未知" * 12,
        "x" * 30,
    ],
)
def test_exact_roundtrip_with_matches_and_missing_text(payload):
    dictionary = ["prefix " * 100 + payload + " suffix", "other public text"]
    compact = encode_node_pointers(payload, dictionary)
    if compact is not None:
        assert decode_node_pointers(compact.bits, dictionary) == payload
    for codec in (compress_payload, _compress_payload_legacy):
        result = codec(payload, dictionary)
        assert decompress_after_embed_prefix(result["compressed"], dictionary, 0, 0) == payload


def test_node_ids_reduce_overhead_and_retain_source_coordinates():
    payload = "Meet me at the station at noon!"
    dictionary = ["A " * 200 + payload]
    encoded = compress_payload(payload, dictionary)
    legacy = _compress_payload_legacy(payload, dictionary)
    assert encoded["codec"] == "oppression_node_v1"
    assert encoded["compressedLength"] < legacy["compressedLength"]
    assert encoded["compressedLength"] < len(payload.encode("utf-8")) * 8
    for reference in encoded["references"]:
        assert (
            dictionary[reference["doc"]][reference["idx"] : reference["idx"] + reference["len"]]
            == payload
        )
    assert decompress_after_embed_prefix(encoded["compressed"], dictionary, 0, 0) == payload


def test_legacy_artifact_and_uncompressed_fallback_remain_readable():
    # Frozen old-format pointer: doc 0, character offset 0, match length 3.
    assert decompress_after_embed_prefix("1100011", ["abc"], 0, 0) == "abc"
    for payload, dictionary in [("abc", []), ("?", ["xyz"]), ("word " * 60, ["word " * 300])]:
        encoded = compress_payload(payload, dictionary)
        legacy = _compress_payload_legacy(payload, dictionary)
        assert encoded["compressedLength"] <= legacy["compressedLength"]
        assert decompress_after_embed_prefix(encoded["compressed"], dictionary, 0, 0) == payload


def test_shared_dictionary_is_order_independent_and_keeps_exact_text():
    posts = [{"selftext": "A 12!"}, {"selftext": "a 12!"}, {"selftext": "A 12!"}]
    assert build_shared_payload_dictionary(posts) == ["A 12!", "a 12!"]
    assert build_shared_payload_dictionary(list(reversed(posts))) == ["A 12!", "a 12!"]


def test_receiver_rebuilds_identical_ids_without_sender_cache():
    dictionary = ["First public document.\n", "Meet  me at 12:30! café receipt."]
    payload = "Meet  me at 12:30! café receipt. Unknown ٤٢."
    encoded = encode_node_pointers(payload, dictionary)
    assert encoded is not None
    oppression_codec._build_trie.cache_clear()
    assert decode_node_pointers(encoded.bits, list(dictionary)) == payload


def test_bounded_trie_spells_missing_text_instead_of_dropping_it(monkeypatch):
    oppression_codec._build_trie.cache_clear()
    monkeypatch.setattr(oppression_codec, "MAX_TRIE_NODES", 8)
    dictionary = ["first public document with several tokens", "second entirely different document"]
    payload = "second entirely different document! ١٢٣"
    encoded = encode_node_pointers(payload, dictionary)
    assert encoded is not None
    assert len(oppression_codec._build_trie(tuple(dictionary)).tokens) <= 8
    assert decode_node_pointers(encoded.bits, dictionary) == payload
    oppression_codec._build_trie.cache_clear()


@pytest.mark.parametrize("bits", ["1", "0", "000000000", "000000001", "00000000111000011", "2"])
def test_node_decoder_rejects_truncated_or_invalid_records(bits):
    assert decode_node_pointers(bits, ["hello world"]) is None


def test_node_decoder_rejects_root_and_out_of_range_ids():
    # One-token corpus has just root ID 0 and token ID 1.
    assert decode_node_pointers("10", ["hello"]) is None
    assert decode_node_pointers("1", [""]) is None
    assert decode_node_pointers("111111111", ["hello world"]) is None


def test_literal_byte_chunks_preserve_multibyte_characters_at_255_byte_boundary():
    payload = "a" * 254 + "🙂" + "b" * 300
    compact = encode_node_pointers(payload, ["unrelated public words"])
    assert compact is not None
    assert decode_node_pointers(compact.bits, ["unrelated public words"]) == payload


def test_version_escape_rejects_unknown_versions_and_empty_body():
    dictionary = ["hello world"]
    escape = "11" + encode_int(len(dictionary), len(dictionary))
    for suffix in ("", "0", "01", "10", "11", "00"):
        assert decompress_after_embed_prefix(escape + suffix, dictionary, 0, 0) is None


def test_mixed_unicode_and_literal_runs_roundtrip_without_size_regression():
    rng = random.Random(20261003)
    alphabet = "Ab12 !\t\né中🙂"
    dictionary = ["A " * 200 + "Ab12 !\té中🙂\n" * 5]
    for _ in range(50):
        payload = "".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 60)))
        compact = encode_node_pointers(payload, dictionary)
        assert compact is not None
        assert decode_node_pointers(compact.bits, dictionary) == payload
        result = compress_payload(payload, dictionary)
        assert (
            result["compressedLength"]
            <= _compress_payload_legacy(payload, dictionary)["compressedLength"]
        )
        assert decompress_after_embed_prefix(result["compressed"], dictionary, 0, 0) == payload


@pytest.mark.parametrize("transform", ["hmac_xor_v1", "secure_compact_v2"])
def test_secure_multi_frame_preparation_keeps_existing_raw_protected_format(monkeypatch, transform):
    from workflows.pipelines.stego import StegoPipeline

    monkeypatch.setenv("WORKFLOW_PAYLOAD_TRANSFORM", transform)
    monkeypatch.setenv("WORKFLOW_ENCODING_SECRET", "oppression-test-secret")
    payload = "Meet me at 12:30! مرحبا"
    sender = StegoPipeline.__new__(StegoPipeline)
    prepared = sender._prepare_multi_frame_payload_bits(payload, [{"selftext": payload}])
    assert prepared["payload_bits"].startswith("0")
    assert prepared["dictionary_hash"] is None
    assert (
        decompress_after_embed_prefix(prepared["payload_bits"], [], 0, 0)
        == prepared["protected_payload"]
    )
    assert (
        unprotect_payload(prepared["protected_payload"], transform, "oppression-test-secret")
        == payload
    )
