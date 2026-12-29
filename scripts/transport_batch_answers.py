"""Verify the structured, blinded answers in the December 27 supplement offline.

No inference, message contents or interview questions are needed to check the
receipts. Each numbered response is joined to its *own* set of legal choices.
The private joins stay on disk beside the original local study.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

Row = dict[str, Any]
MODEL = "gpt-6-luna"


class Answer(BaseModel):
    """Opaque local join fields with one validated answer."""

    model_config = ConfigDict(frozen=True, strict=True)
    metadata: Row
    value: int | str


def _unique(items: list[tuple[str, Any]]) -> Row:
    result: Row = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON field in blinded response")
        result[key] = value
    return result


def _canonical(obj: Any) -> bytes:
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _verify_receipt(receipt: Row, raw: bytes, manifest: Row, schema: Row) -> None:
    if (
        receipt.get("model") != MODEL
        or receipt.get("effort") != "high"
        or receipt.get("exit_code") != 0
        or receipt.get("events", []).count("turn.completed") != 1
        or "agent_message" not in receipt.get("items", [])
        or set(receipt["items"]) - {"agent_message", "reasoning"}
    ):
        raise ValueError("Unexpected model, tool use or incomplete inference")
    if (
        receipt["prompt_hash"] != manifest["prompt_hash"]
        or receipt["response_hash"] != hashlib.sha256(raw).hexdigest()
        or manifest["schema_hash"] != hashlib.sha256(_canonical(schema)).hexdigest()
    ):
        raise ValueError("Changed inputs or response")


def _schema(keys: list[Row]) -> Row:
    fields = {}
    for i, key in enumerate(keys, 1):
        choices = key["options"]
        if not choices or type(choices[0]) not in (str, int):
            raise ValueError("Expected integer or text choices")
        if len(set(choices)) != len(choices) or any(
            type(c) is not type(choices[0]) for c in choices
        ):
            raise ValueError("Inconsistent choices")
        kind = "integer" if type(choices[0]) is int else "string"
        fields[f"q{i:02d}"] = {"type": kind, "enum": choices}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": fields,
        "required": list(fields),
    }


def answers(root: Path, group: str) -> list[Answer]:
    """Fail closed on duplicate labels, additional fields and type coercion such as true == 1."""
    directory = root / "luna" / group
    manifest = json.loads(
        (root / "luna-keys" / f"{group}.json").read_bytes(), object_pairs_hook=_unique
    )
    receipt = json.loads((directory / "receipt.json").read_bytes(), object_pairs_hook=_unique)
    schema = json.loads(
        (directory / "response.schema.json").read_bytes(), object_pairs_hook=_unique
    )
    raw = (directory / "final.txt").read_bytes()
    _verify_receipt(receipt, raw, manifest, schema)
    keys = manifest["keys"]
    data = json.loads(raw, object_pairs_hook=_unique)
    if not keys or _canonical(schema) != _canonical(_schema(keys)):
        raise ValueError("Answer schema differs from the blinded assignment")
    if not isinstance(data, dict) or set(data) != set(schema["required"]):
        raise ValueError("Missing or unexpected question labels")
    result = []
    for label, key in zip(schema["required"], keys, strict=True):
        value = data[label]
        legal = key["options"]
        if type(value) is not type(legal[0]) or value not in legal:
            raise ValueError("Answer outside this question's choices")
        result.append(Answer(metadata=key, value=value))
    return result


def complete_groups(root: Path, prefix: str, count: int, size: int) -> list[list[Answer]]:
    """Use only the planned, contiguous question blocks for each pass."""
    groups = []
    for i, start in enumerate(range(0, count, size)):
        group = answers(root, f"{prefix}-{i:02d}")
        if len(group) != min(size, count - start):
            raise ValueError("Unexpected number of questions")
        groups.append(group)
    return groups
