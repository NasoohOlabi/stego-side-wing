from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _load_module():
    path = (
        Path(__file__).resolve().parents[2]
        / "scripts"
        / "run_single_post_twice_no_cache.py"
    )
    spec = importlib.util.spec_from_file_location("run_single_post_twice_no_cache", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pass(*, succeeded: bool, stego: str, receiver: str) -> dict:
    return {
        "succeeded": succeeded,
        "stego": {"stego_text": stego},
        "receiver": {"payload": receiver},
    }


def test_identical_passes_are_a_determinism_pass() -> None:
    module = _load_module()
    row = _pass(succeeded=True, stego="same comment", receiver="secret")

    summary = module.summarize_repeats([row, row, row])

    assert summary["repeats"] == 3
    assert summary["determinism_pass"] is True
    assert summary["all_succeeded"] is True
    assert summary["same_stego_hash"] is True
    assert summary["same_receiver_hash"] is True


def test_divergent_stego_text_fails() -> None:
    module = _load_module()
    summary = module.summarize_repeats(
        [
            _pass(succeeded=True, stego="first", receiver="secret"),
            _pass(succeeded=True, stego="second", receiver="secret"),
        ]
    )

    assert summary["determinism_pass"] is False
    assert summary["same_stego_hash"] is False
    assert summary["same_succeeded"] is True


def test_one_failed_pass_fails_the_run() -> None:
    module = _load_module()
    summary = module.summarize_repeats(
        [
            _pass(succeeded=True, stego="same", receiver="secret"),
            _pass(succeeded=False, stego="same", receiver="secret"),
        ]
    )

    assert summary["all_succeeded"] is False
    assert summary["same_succeeded"] is False
    assert summary["determinism_pass"] is False


def test_repeats_below_two_is_rejected() -> None:
    module = _load_module()
    with pytest.raises(ValueError, match="repeats must be >= 2"):
        module.summarize_repeats([_pass(succeeded=True, stego="x", receiver="y")])
