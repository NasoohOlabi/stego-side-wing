"""Provenance manifest for a historical expanded log. The source rows stay put."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path


def _load_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "write_expanded_log_manifest.py"
    spec = importlib.util.spec_from_file_location("write_expanded_log_manifest", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_expanded_log_manifest_hashes_bytes_without_rewriting_rows(tmp_path: Path) -> None:
    module = _load_module()
    source = tmp_path / "results.jsonl"
    original = (
        b'{"accepted": true, "recovery": "audit_assisted_compressed_full"}\n{"accepted": false}\n'
    )
    source.write_bytes(original)

    manifest = module.write_manifest(source)
    again = module.write_manifest(source)

    assert source.read_bytes() == original
    assert manifest == again
    assert manifest["object_line_count"] == 2
    assert manifest["byte_length"] == len(original)
    assert manifest["does_not_relabel_recovery"] is True
    assert manifest["sha256"] == module.hashlib.sha256(original).hexdigest()
    written = json.loads((tmp_path / "expanded_log_manifest.json").read_text(encoding="utf-8"))
    assert written["sha256"] == manifest["sha256"]
