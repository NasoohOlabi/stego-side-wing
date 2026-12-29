"""Cross-check exact loss counting against small exhaustive codewords and the actual masks."""

import sys
from itertools import combinations
from pathlib import Path

import pytest

from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.transport_codec import TransportProfile, encode_packets

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import check_transport_loss_budget as budget
import replay_transport_followups as replay


def _small():
    profile = TransportProfile(data_bytes=10, parity_bytes=4, addressing="roster")
    original = encode_packets("ok", 0, profile)
    rows = [
        Observation(post_id=f"p-{i // 3}", comment_id=f"r-{i}", packet=packet)
        for i, packet in enumerate(original)
    ]
    rows[0].packet = original[0].model_copy(update={"value": original[0].value ^ 1})
    rows[2].packet = None
    return replay.Archive(name="small", profile=profile, expected={0: "ok"}, observed=rows)


def test_removing_an_error_can_improve_the_budget():
    trial = _small()
    (part,) = budget.blocks(trial, compress=False)
    assert part.margin == 1
    assert not part.covered((1 << 1) | (1 << 3))
    assert part.covered(1 | (1 << 1) | (1 << 3))
    assert part.covered(1 << 2)
    assert part.wrong == 1


def test_exact_counts_match_all_small_subsets_including_the_rejected_reply():
    trial = _small()
    parts = budget.blocks(trial, compress=False)
    n = len(trial.observed)
    ways = budget.subset_counts(parts, n)
    for count in range(n + 1):
        inside = 0
        for indices in combinations(range(n), count):
            covered = parts[0].covered(sum(1 << i for i in indices))
            if count <= 4:
                rows = [r for i, r in enumerate(trial.observed) if i not in indices]
                decoded = assemble_messages(rows, trial.profile, "plain")
                assert covered == any(
                    m["succeeded"] and m["payload"] == "ok" for m in decoded["messages"]
                )
            inside += covered
        assert inside == (ways[count] if count < len(ways) else 0)


def test_mixed_groups_and_deletions_across_interleaved_blocks():
    profile = TransportProfile(
        data_bytes=10, parity_bytes=2, interleave_depth=2, addressing="roster"
    )
    inputs = {0: "ok", 1: "two blocks"}
    rows = [
        Observation(post_id=f"p-{q.sequence}", comment_id=f"r-{i}-{q.sequence}", packet=q)
        for i, text in inputs.items()
        for q in encode_packets(text, i, profile, stream_count=2)
    ]
    trial = replay.Archive(name="mixed", profile=profile, observed=rows, expected=inputs)
    blocks = budget.blocks(trial, compress=False)
    assert len(blocks) == 4 and [b.margin for b in blocks] == [2] * 4
    assert [b.covered(0b10101) for b in blocks] == [False, True, True, True]
    assert all(b.covered(0b111) for b in blocks)
    assert budget.subset_counts(blocks, 48)[3] == 48 * 47 * 46 // 6 - 4 * (12 * 11 * 10 // 6)


@pytest.mark.parametrize("kind", ["reply", "post", "burst"])
def test_independent_mask_generator_removes_the_same_occurrences(kind):
    trial = _small()
    for lost, survivors in zip(
        budget.masks(trial, kind, 30), replay.survivors(trial, kind, 30, 1000), strict=True
    ):
        assert survivors == [r for i, r in enumerate(trial.observed) if not lost & (1 << i)]


def test_rejects_ambiguous_addresses_or_unsupported_fragment_profiles():
    trial = _small()
    trial.observed.append(trial.observed[0])
    with pytest.raises(ValueError, match="duplicate byte"):
        budget.blocks(trial, compress=False)
    trial.profile = trial.profile.model_copy(update={"fragment_bits": 4})
    with pytest.raises(ValueError, match="whole byte"):
        budget.blocks(trial, compress=False)
