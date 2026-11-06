"""Exact-text adaptation of OPPRESSION's sliding-window trie/node-ID codec.

Algorithm reference: Stego-Punk-Lab/OPPRESSION, Tree_Node/node_id_tree.py,
commit 26a68a54ad84a6ae929510cb06a922fb8b5dbe4a. Unlike its word sanitizer
and null-pointer mode, every character is preserved and misses are literals.
"""

import re
from functools import lru_cache

from pydantic import BaseModel, Field, validate_call

OPPRESSION_VERSION = "00"
OPPRESSION_DEPTH = 16
MAX_TRIE_NODES = 100_000
MAX_LITERAL_BYTES = 255
_TOKEN_PATTERN = re.compile(r"\w+|\s+|[^\w\s]", re.UNICODE)


class PointerTrie(BaseModel):
    """Deterministic phrase trie with first-occurrence source coordinates."""

    children: list[dict[str, int]] = Field(default_factory=lambda: [{}])
    parents: list[int] = Field(default_factory=lambda: [0])
    tokens: list[str] = Field(default_factory=lambda: [""])
    documents: list[int] = Field(default_factory=lambda: [0])
    offsets: list[int] = Field(default_factory=lambda: [0])


class PointerEncoding(BaseModel):
    """Compact bitstream and source references for artifact observability."""

    bits: str
    references: list[dict[str, int | None]]


def _index_sequence(trie: PointerTrie, tokens: list[str], document: int, offset: int) -> None:
    node = 0
    for token in tokens:
        child = trie.children[node].get(token)
        if child is None:
            if len(trie.tokens) >= MAX_TRIE_NODES:
                return
            child = len(trie.tokens)
            trie.children[node][token] = child
            trie.children.append({})
            trie.parents.append(node)
            trie.tokens.append(token)
            trie.documents.append(document)
            trie.offsets.append(offset)
        node = child


@lru_cache(maxsize=4)
def _build_trie(dictionary: tuple[str, ...]) -> PointerTrie:
    trie = PointerTrie()
    for document, text in enumerate(dictionary):
        tokens = _TOKEN_PATTERN.findall(text)
        offset = 0
        for index, token in enumerate(tokens):
            _index_sequence(trie, tokens[index : index + OPPRESSION_DEPTH], document, offset)
            offset += len(token)
    return trie


def _matches(trie: PointerTrie, tokens: list[str], start: int) -> list[tuple[int, int]]:
    node = 0
    matches: list[tuple[int, int]] = []
    for index in range(start, min(len(tokens), start + OPPRESSION_DEPTH)):
        child = trie.children[node].get(tokens[index])
        if child is None:
            break
        node = child
        matches.append((index + 1, node))
    return matches


def _literal_bits(text: str) -> str:
    raw = text.encode("utf-8")
    return "".join(
        "0" + format(len(chunk), "08b") + "".join(format(byte, "08b") for byte in chunk)
        for start in range(0, len(raw), MAX_LITERAL_BYTES)
        if (chunk := raw[start : start + MAX_LITERAL_BYTES])
    )


def _literal_options(tokens: list[str], start: int) -> list[tuple[int, str]]:
    options: list[tuple[int, str]] = []
    text = ""
    for end in range(start + 1, min(len(tokens), start + MAX_LITERAL_BYTES) + 1):
        text += tokens[end - 1]
        if len(text.encode("utf-8")) > MAX_LITERAL_BYTES and end > start + 1:
            break
        options.append((end, _literal_bits(text)))
    return options


def _best_records(tokens: list[str], trie: PointerTrie) -> list[tuple[int, int, str]]:
    width = (len(trie.tokens) - 1).bit_length()
    costs = [0] * (len(tokens) + 1)
    choices: list[tuple[int, int, str]] = [(0, 0, "")] * len(tokens)
    for start in range(len(tokens) - 1, -1, -1):
        candidates = [(end, 0, bits) for end, bits in _literal_options(tokens, start)]
        candidates.extend(
            (end, node, "1" + format(node, f"0{width}b"))
            for end, node in _matches(trie, tokens, start)
        )
        best = min(candidates, key=lambda candidate: len(candidate[2]) + costs[candidate[0]])
        choices[start] = best
        costs[start] = len(best[2]) + costs[best[0]]
    records: list[tuple[int, int, str]] = []
    cursor = 0
    while cursor < len(tokens):
        record = choices[cursor]
        records.append(record)
        cursor = record[0]
    return records


def _record_references(
    records: list[tuple[int, int, str]], tokens: list[str], trie: PointerTrie
) -> list[dict[str, int | None]]:
    references: list[dict[str, int | None]] = []
    start = 0
    char_offset = 0
    for end, node, _ in records:
        length = sum(len(token) for token in tokens[start:end])
        references.append(
            {
                "doc": trie.documents[node] if node else None,
                "idx": trie.offsets[node] if node else char_offset,
                "len": length,
                "node": node or None,
            }
        )
        start = end
        char_offset += length
    return references


@validate_call
def encode_node_pointers(payload: str, dictionary: list[str]) -> PointerEncoding | None:
    """Replace exact token sequences with deterministic IDs, spelling every miss."""
    if not payload or not dictionary:
        return None
    trie = _build_trie(tuple(dictionary))
    if len(trie.tokens) == 1:
        return None
    tokens = _TOKEN_PATTERN.findall(payload)
    records = _best_records(tokens, trie)
    return PointerEncoding(
        bits="".join(record[2] for record in records),
        references=_record_references(records, tokens, trie),
    )


def _phrase_bytes(trie: PointerTrie, node: int) -> bytes:
    tokens: list[str] = []
    while node:
        tokens.append(trie.tokens[node])
        node = trie.parents[node]
    return "".join(reversed(tokens)).encode("utf-8")


def _read_record(bits: str, pos: int, trie: PointerTrie) -> tuple[bytes, int] | None:
    pointer = bits[pos] == "1"
    width = (len(trie.tokens) - 1).bit_length() if pointer else 8
    end = pos + 1 + width
    if width == 0 or end > len(bits):
        return None
    value = int(bits[pos + 1 : end], 2)
    if pointer:
        return (_phrase_bytes(trie, value), end) if 0 < value < len(trie.tokens) else None
    literal_end = end + value * 8
    if value == 0 or literal_end > len(bits):
        return None
    raw = bytes(int(bits[index : index + 8], 2) for index in range(end, literal_end, 8))
    return raw, literal_end


@validate_call
def decode_node_pointers(bits: str, dictionary: list[str]) -> str | None:
    """Decode exact text; reject invalid IDs, truncated records, and invalid UTF-8."""
    if not dictionary or set(bits) - {"0", "1"}:
        return None
    trie = _build_trie(tuple(dictionary))
    pos = 0
    parts: list[bytes] = []
    while pos < len(bits):
        record = _read_record(bits, pos, trie)
        if record is None:
            return None
        raw, pos = record
        parts.append(raw)
    try:
        return b"".join(parts).decode("utf-8")
    except UnicodeDecodeError:
        return None
