"""Write an immutable content manifest beside a historical expanded results log.

The source JSONL is hashed and counted. It is not rewritten, and recovery
labels inside it are not changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOG = (
    ROOT / "metrics" / "zlg_comparison_runs" / "zlg_lucid_fresh_6x_20260815" / "results.jsonl"
)


def _canonical_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def object_line_count(raw: bytes) -> int:
    count = 0
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            count += 1
    return count


def build_manifest(source: Path) -> dict[str, Any]:
    raw = source.read_bytes()
    return {
        "schema": "expanded_log_manifest/v1",
        "role": "historical_expanded_generation_log_provenance",
        "source_file": source.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "byte_length": len(raw),
        "object_line_count": object_line_count(raw),
        "does_not_relabel_recovery": True,
        "note": (
            "Content identity of the historical expanded generation log. "
            "This manifest does not alter source rows or turn audit-assisted "
            "recovery into independent payload recovery."
        ),
    }


def write_manifest(source: Path, destination: Path | None = None) -> dict[str, Any]:
    manifest = build_manifest(source)
    target = destination or source.with_name("expanded_log_manifest.json")
    content = _canonical_bytes(manifest)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as stream:
            stream.write(content)
    except FileExistsError:
        if target.read_bytes() != content:
            raise ValueError(
                f"Refusing to replace a different expanded-log manifest: {target}"
            ) from None
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_LOG)
    parser.add_argument("--destination", type=Path, default=None)
    args = parser.parse_args()
    write_manifest(args.source, args.destination)


if __name__ == "__main__":
    main()
