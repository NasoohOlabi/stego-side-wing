"""Seeded 32 KiB Reed-Solomon experiments and exact independent-erasure probabilities.

No model calls. The synthetic carrier has two 4-bit fragments per post.
"""

from __future__ import annotations

import argparse
import json
import random
import string
import sys
from math import comb, fsum
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from workflows.utils.transport_codec import (
    Packet,
    TransportProfile,
    encode_packets,
    recover_streams,
)


def recovery_probability(
    profile: TransportProfile, size: int, probability: float, *, independent_fragments: bool
) -> float:
    """All codewords must have at most r missing bytes. Any absent fragment loses the byte."""
    if not 0 <= probability <= 1 or size < 0:
        raise ValueError("Invalid loss probability or size")
    p = 1 - (1 - probability) ** profile.parts if independent_fragments else probability
    n = profile.block_bytes
    ok = fsum(comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(profile.parity_bytes + 1))
    return min(1.0, ok) ** (profile.frame_count(size) // profile.block_frames)


def _survivors(packets: list[Packet], seed: int, probability: float, paired: bool) -> list[Packet]:
    rng = random.Random(seed)
    step = 2 if paired else 1
    return [
        packet
        for i in range(0, len(packets), step)
        if rng.random() >= probability
        for packet in packets[i : i + step]
    ]


def _check(packets: list[Packet], profile: TransportProfile, payload: str) -> dict[str, Any]:
    reports = recover_streams(packets, profile)
    body = reports[0].protected_payload if reports else None
    return {
        "observed_frames": len(packets),
        "exact": body == payload,
        "silent_mismatch": body is not None and body != payload,
        "error": reports[0].error if reports else "no_observations",
    }


def _random_cases(
    payload: str, packets: list[Packet], profile: TransportProfile, seed: int
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for paired in (True, False):
        for probability in (0.05, 0.1, 0.15, 0.2, 0.25):
            predicted = recovery_probability(
                profile, len(payload), probability, independent_fragments=not paired
            )
            kept = _survivors(packets, seed, probability, paired)
            rows.append(
                {
                    "loss_unit": "post_pair" if paired else "reply",
                    "probability": probability,
                    "model_exact_probability": predicted,
                    **_check(kept, profile, payload),
                }
            )
    return rows


def _experiment(payload: str, seed: int, data: int, depth: int) -> dict[str, Any]:
    profile = TransportProfile(
        data_bytes=data,
        parity_bytes=128 - data,
        interleave_depth=depth,
        stream_bits=1,
        sequence_bits=1,
        fragment_bits=4,
        addressing="roster",
    )
    packets = encode_packets(payload, 1, profile)
    limit = profile.parity_bytes * depth
    counts = sorted({32, 33, 576, 577, limit, limit + 1})
    return {
        "profile": profile.model_dump(),
        "frames": len(packets),
        "burst": [
            {"lost_post_pairs": n, **_check(packets[2 * n :], profile, payload)} for n in counts
        ],
        "random": _random_cases(payload, packets, profile, seed),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=511)
    args = parser.parse_args()
    payload = "".join(
        random.Random(args.seed).choices(string.ascii_letters + string.digits, k=32768)
    )
    reports = [
        _experiment(payload, args.seed, data, depth)
        for data, depth in ((96, 1), (96, 18), (80, 10))
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"bytes": len(payload), "seed": args.seed, "reports": reports}, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
