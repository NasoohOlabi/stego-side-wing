# Multi-post transport validation, 2026-12-26

The post-level sender and receiver recovered 32,768 seeded ASCII bytes exactly.
The test exercised plain payload preparation, compression selection, CRC framing,
parent and tangent selection, comment insertion, sender removal, observation,
reassembly and decoding. A deterministic adapter used the selected tangent as
the reply and looked up its text at the receiver. The receiver got the feed
in reverse post order and a separate ordered list of post and comment IDs.
It received no sender bitstrings or audit data.

Each synthetic post offered seven comments plus root and eight tangents,
giving six recoverable bits per reply. With up to three replies per post,
43,711 replies used 14,571 of 15,000 available posts. The stream contained
262,144 source bits, one codec flag, 86 control bits, and 32 CRC bits.
Three trailing padding bits filled the last reply. The test took 7.67 seconds
on this machine including fixture construction. This timing excludes model
inference and network delivery.

A second run recovered the four ASCII bytes of “test” across six saved
snapshots with one reply each. Across all 55 distinct prepared snapshot IDs
present locally, summing selection_channel_capacity_report recoverable widths
gave 911 bits for one reply per post before overhead. This is a capacity
calculation. Only the six named fixtures underwent the snapshot round trip.

Two separate messages (English and Arabic) shared a shuffled feed with
disjoint posts and separate reference lists. Both decoded. Dropping the last
reference, reversing order, duplicating a reference, splicing the two lists,
and concatenating them all failed in these fixtures. No missing data was repaired.

## Scope of this initial test

This initial result supports offline reassembly with known message membership
and order. At the time, the sender restarted comment IDs at `mf_1` on every
call. Subsequent changes made IDs unique and removed the sender's previous
replies before planning. The reference-based receiver still requires ordered
post and comment IDs. The [follow-up protocol](2026-12-26-transport-protocol.md)
separates the later packet experiments from these initial tests. It also
explains why the 55 older snapshots support only a transport stress test.
The [implementation guide](../reference/multimessage-transport.md) describes
both recovery paths and the separate parent-conditioned planning optimization.

## Reproduction

Run from the backend root in PowerShell. The snapshot test requires the six
local prepared JSON files named in the test. Omit its switch on a clean checkout.

    $env:RUN_LARGE_TRANSPORT = "1"
    $env:RUN_SNAPSHOT_TRANSPORT = "1"
    uv run pytest src/tests/test_multiframe_transport.py --durations=3

The post-level planner now computes a running capacity sum and adjusts only
the gamma-coded count width during its search. It builds at most two complete
streams. The receiver joins unambiguous candidates once before parsing.
Ambiguous candidates retain the existing search. No wire format changed.
