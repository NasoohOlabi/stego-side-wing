# Exact OPPRESSION pointers and 25-post batch

Implemented an exact-text adaptation of the trie-node codec in
[OPPRESSION's author implementation](https://github.com/Stego-Punk-Lab/OPPRESSION/blob/26a68a54ad84a6ae929510cb06a922fb8b5dbe4a/Tree_Node/node_id_tree.py),
pinned to revision `26a68a54ad84a6ae929510cb06a922fb8b5dbe4a`.

## Implementation

- [oppression_codec.py](../../src/workflows/utils/oppression_codec.py) builds deterministic
  sliding-window tries over exact word, whitespace, and punctuation tokens. References
  transmit a single node ID. UTF-8 literals preserve missing text rather than skipping it.
  Case, digits, spacing, punctuation, and Unicode survive unchanged. Depth is 16 tokens;
  the trie is capped at 100,000 nodes and four tries are cached.
- [stego_codec.py](../../src/workflows/utils/stego_codec.py) chooses the shortest complete
  encoding among compact node IDs, existing character spans, and raw UTF-8. The impossible
  legacy document index `D` reserves a version escape. Existing artifacts remain readable.
- The plain multi-frame sender now compresses against a sorted, deduplicated dictionary
  from the frozen posts. The receiver removes sender replies and rebuilds the same
  dictionary. Secure payload transforms retain their prior raw protected-payload path.
- [The batch runner](../../scripts/run_multi_frame_batch_e2e.py) records compression costs,
  separates public receiver inputs from sender-private traces, and requires exact recovery
  for an enabled receiver check to count as successful. No prompt text, TangentsDB admission,
  or generation/decoder policy was changed.

## Verification

- Full suite: **903 passed, 1 skipped**. The golden fixture changed only by adding three
  compression metadata fields; its historical bitstream remains identical.
- Ruff and strict Pyright checks pass for the edited implementation modules and runner.
  Repository-wide Pyright reports 104 existing errors outside those edited modules.
- Tests cover old artifacts, exact Unicode and punctuation, literal byte boundaries,
  malformed records, invalid node IDs, unsupported versions, mixed literal/reference runs,
  no increase versus legacy bit counts, secure-path compatibility, and independent
  multi-frame recovery with reordered public snapshots.
- All **25 real frozen contexts** recovered exactly in the supplemental offline transport
  check. That check uses exact-tangent carriers/classification and exercises no LLM; it
  is separate from live generation outcomes.

## Batch inputs and compression

Run directory:
`metrics/e2e_runs/oppression25_fresh_20261003T113428Z/`.
The manifest freezes 25 posts from
`datasets/prep_runs/LUCID/tangents_db_v1_fresh/news_angles/`, recording source hashes,
working-tree state, upstream revision, model/settings, GPU, and command.

| Measure over all 25 source excerpts | Bits |
| --- | ---: |
| Original UTF-8 | 7,448 |
| Previous character-pointer streams | 844 |
| Selected new streams, including format headers | 779 |
| Pointer-format saving | 65, or 7.70% |

Twenty-one samples select OPPRESSION node IDs; four retain the smaller legacy encoding.
All 25 fit the multi-frame plan, with 187 planned carrier replies. Framing, integrity,
and padding are accounted separately in each sample's `recovery_meta`.

Replanning those same payloads with the old codec and the same shared dictionaries
requires **198 replies**, compared with **187** using the selected codec: 11 fewer
planned replies (5.56%). Complete streams including framing and integrity shrink
from **2,522 to 2,419 bits** (4.08%). These are planned costs, independent of live
generation success; see `frame_overhead_comparison.json` in the run directory.

This is an intentional source-excerpt codec smoke test, not a compression estimate for
arbitrary secret messages. It uses fixed prepared codebooks under `post_level_v1`, with
Qwen `qwen/qwen3.5-9b` and the existing anchored preset. It does not regenerate
parent-conditioned codebooks and is not a LUCID naturalness or ZLG comparison.

The first exploratory legacy-corpus lane was stopped after repeated carrier-generation
failures and preserved at `metrics/e2e_runs/oppression25_20261003T112741Z/`. It is not pooled
with the fresh lane.

## Completed live batch

All 25 prepared posts were processed; the runner exited successfully. The saved source
and frozen-input hashes match the manifest for every post.

| Outcome | Count |
| --- | ---: |
| Prepared posts processed | 25 |
| Complete generated sequences | 20 |
| Exact independent live recoveries | 7 |
| Generation failures | 5 |
| Receiver failures after complete generation | 13 |
| Saved carrier artifacts from complete sequences | 149 |
| Additional generated replies in aborted private traces | 6 |

Exact recovery was **7/25 attempted posts (28%)**, or **7/20 complete sequences (35%)**.
Five receiver failures failed the integrity check; eight could not reconstruct a valid
compact stream. For sample 2, the independent receiver selected different angle indices
from those accepted by the sender, and the integrity check rejected the resulting bits.
The live selection channel remains unreliable in this batch even though all 25 offline
codec/transport checks recovered exactly.

- [Batch summary](../../metrics/e2e_runs/oppression25_fresh_20261003T113428Z/summary.json)
  preserves every attempt and its compression metadata.
- [Verification summary](../../metrics/e2e_runs/oppression25_fresh_20261003T113428Z/verification_summary.json)
  separates generation and receiver failures and verifies input hashes and output files.
- Public receiver snapshots and sender-private traces are stored separately under the
  run directory. Partial generations remain in the private traces; they are excluded
  from the 149 complete-sequence carrier artifacts.

Pointer-format savings are measured over all 25 planned payloads, including failed live
attempts. Generation and receiver failures are included in the reported delivery rate.
