"""Check the research adapter satisfies the real sender metadata contract."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace


def _module():
    path = Path(__file__).resolve().parents[2] / "scripts/run_recovery_development_pilot.py"
    spec = importlib.util.spec_from_file_location("recovery_development", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_adapter_reports_call_metadata_and_preserves_visible_unicode(tmp_path, monkeypatch):
    module = _module()

    def run(command, **kwargs):
        Path(command[command.index("--output-last-message") + 1]).write_text(
            "café — don't", encoding="utf-8"
        )
        return SimpleNamespace(
            returncode=0, stdout=json.dumps({"usage": {"input_tokens": 10, "output_tokens": 4}})
        )

    monkeypatch.setattr(module.subprocess, "run", run)
    adapter = module.LunaAdapter(tmp_path, module.PilotConfig())
    assert adapter.last_call_metadata == {}
    assert adapter.call_llm("test", temperature=0.7) == "café — don't"
    assert adapter.last_call_metadata["model"] == "gpt-6-luna"
    assert adapter.last_call_metadata["prompt_tokens"] == 10
    assert adapter.last_call_metadata["completion_tokens"] == 4
    assert (
        json.loads((tmp_path / "llm_calls/call_0001.json").read_text())["effective_temperature"]
        is None
    )
