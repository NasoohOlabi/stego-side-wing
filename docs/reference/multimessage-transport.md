# Sending and recovering several messages locally

The backend has two multi-comment paths. `encode_payload_frames` and
`run_multi_frame` retain the paper's reference-based CRC format. They require
an ordered list of post and comment IDs. `encode_messages` and `run_messages`
use a new, opt-in packet format called `selection_rs_v1`. Its receiver takes
a feed, a known sender identity and an agreed profile. Neither path publishes
anything. The new path also has `run_multi_message_stego` and
`run_multi_message_receiver` wrappers in the workflow runner.

The [30-transfer study](../reports/2026-12-27-transport-validity-results.md)
tests short files, ordinary traffic and changes to conversation order.
The [two-reader comparison](../results/2026-12-27-transport-readers.md)
also covers the single transfer of two compressible 32 KiB files.

## Running a small trial

Use Python 3.13 or later and run from the backend root. The live evaluation
CLI requires the named model to be loaded in LM Studio at 127.0.0.1 port
8081 and the local MiniLM weights to be cached. The examples below use
the original anchored generation prompt, plain text, one sample, and the
same model for validation and independent reception. The source panel and
the experiment output must be separate directories. Pick new output names
for a new experiment.

```powershell
uv sync --locked --inexact
$run = Join-Path $env:LOCALAPPDATA 'transport-example'
$model = 'prism-ml/bonsai-27b'
uv run python scripts/prepare_transport_posts.py --source-dir datasets/news_cleaned --exclude-dir metrics/benchmark/prepared_angles --count 128 --output-dir "$run/panel"
$panel = "$run/panel/posts"
uv run python scripts/run_transport_eval.py --angles-dir $panel --run-dir "$run/trial" --model $model --streams 2 --payload-bytes 16 --data-bytes 24 --parity-bytes 16 --roster-slot-bits 0 --max-frames-per-post 1 --max-retries 1 --post-limit 40 --seed 1806 --ranked-validation
uv run python scripts/analyze_transport_eval.py --angles-dir $panel --run-dir "$run/trial"
uv run python scripts/redeliver_transport.py --angles-dir $panel --public-replies "$run/trial/sample-0000/public_replies.json" --run-dir "$run/recheck" --model $model --drop-posts 8
uv run python scripts/judge_transport_eval.py --angles-dir $panel --sample-dir "$run/trial/sample-0000" --run-dir "$run/quality" --model $model
```

Preparation keeps title, thread metadata and a bounded prefix of the comment
tree. It excludes cached summaries and search results. The example uses
32 deterministic topic choices drawn from the thread and at most 127
usable comments. Existing archived inputs may be used directly if they
have matching topic lists at both endpoints. The runner rejects exact
cross-post list reuse by default. The opt-out is intended for reproduction
of previously identified data-quality problems.

The `STOP` file in a run directory stops a trial at the next checkpoint.
Remove it and repeat the same command to continue. `--until` accepts a
timestamp with an explicit UTC offset. Journal replay requires matching
inputs, snapshots, configuration, prompt files and code hashes. A new
directory is required when these change. Each call log records the role,
model, status, token counts, prompt hashes and elapsed time. The turn logs
also contain raw prompts and replies. The private result file includes the
test messages and sender plan. Keep these files local. Use synthetic or
non-sensitive test data only.

If the server reports a model reload, the runner stops even when the
same model identifier is already available again. Checkpoints preserve
completed placements and receiver decisions. Resuming a placement
interrupted during validation can generate a new candidate list, so
the number of HTTP requests can exceed the number of placements.
The [single-attempt replication runner](transport-validity.md) also checks
logged model responses from the unfinished placement before continuing.

For a model that supports disabling reasoning, add `--no-thinking` to a
new trial. This sends `reasoning_effort=none` on generation, validation
and reception without changing the model server's shared defaults.
The [LM Studio release notes](https://lmstudio.ai/changelog/lmstudio/lmstudio-v0.4.8)
describe support for this parameter. Some models ignore or reject it.
The runner records the requested mode and reported reasoning token
count in `calls.jsonl`. A missing count means the server did not supply
it. A reported positive count, a populated reasoning field, or an explicit
rejection of the parameter stops the run before the next placement can
be lost. Inspect the saved call and model settings before resuming.
The option is part of the manifest. Leave it out to use the server
default. `--structured-replies` controls the generation schema separately.

The analyzer verifies that the observed packets reproduce the live receiver
result before injecting loss. Its `public_replies.json` includes the shared
profile, snapshot digests and IDs, topic sampling limit and public comments.
The separate redelivery command drops chosen posts' replies, discards reply
IDs and timestamps, shuffles the remaining replies and posts, then invokes
a fresh receiver. With `--omit-sources` the loader skips the dropped
snapshots entirely. Roster mode retains their public IDs for address
calculation. Inline mode needs no such index at the receiver. All loss is
simulated in memory. The original snapshots stay intact.

## Python API

Set `WORKFLOW_LLM_BACKEND=lm_studio`, `WORKFLOW_LM_STUDIO_MODEL`,
`LM_STUDIO_URL`, `WORKFLOW_STEGO_GENERATION_MODE=model`,
`WORKFLOW_STEGO_PROMPT_STYLE=anchored`, `WORKFLOW_CONTEXT_SAMPLER=post_level_v1`
and `WORKFLOW_PAYLOAD_TRANSFORM=plain` in the process when reproducing the
example below. Use the evaluation CLI for the local-only checks and request
limits in the experiments. Its settings do not change project defaults.

```python
from workflows.pipelines.receiver import ReceiverPipeline
from workflows.pipelines.stego import StegoPipeline
from workflows.pipelines.transport import SendOptions, build_post_roster
from workflows.utils.transport_codec import TransportProfile

profile = TransportProfile(
    data_bytes=24, parity_bytes=16, stream_bits=1,
    sequence_bits=0, addressing="roster",
)
roster = build_post_roster(posts, "sender", profile)
sent = StegoPipeline().encode_messages(
    ["first", "رسالة ثانية"], posts, sender_user_id="sender",
    profile=profile, options=SendOptions(max_retries=1, ranked_validation=True),
)
received = ReceiverPipeline().run_messages(
    sent["posts"][::-1], "sender", profile=profile, payload_transform="plain",
    post_roster=roster,
)
recovered = {
    row["stream_id"]: row["payload"]
    for row in received["messages"] if row["succeeded"]
}
```

This example needs 40 distinct eligible posts, each with at least nine
recoverable selection bits. Each stream has one 40-byte codeword for up to
16 UTF-8 bytes after the header. Check the encoded byte length when using
non-ASCII characters. A list assigns stream IDs starting at zero. A
dictionary permits explicit IDs, including separate sends on the same posts.
Use distinct IDs for messages present in one receiver window. The protocol
does not identify successive sessions that reuse an ID. A batch announces
its stream count in every protected header, so a surviving message can
indicate an entirely missing companion. Separate sends cannot announce an
unknown future message. If nothing survives, the receiver reports failure.

`sent["succeeded"]` means every planned frame was emitted. Its `posts`
are still useful if some placements failed. Receiver success requires
reassembly and payload validation. Inspect each stream separately for
recoverable messages when others fail. The receiver never gets the sender's
selected topic, the original bits, a private frame list or an expected file.

### Reading the sender's erasure budget

The private sender result also includes `sent["erasure_budget"]`. Its
`within_budget` flag is true when every codeword has enough complete bytes
for repair under perfect reading. Each entry in `streams` gives the
`stream_id`, total `missing_bytes`, a `block_margins` list in codeword
order and the flag for that stream. A margin is the number of parity
bytes left after counting losses. A negative margin gives the shortfall.
Zero leaves no room for one more missing byte. Misread bytes, conflicting
replies and changes to the conversation can still prevent recovery.

For four-bit fragments, either missing half erases the byte. Losing both
halves erases it once. The calculation reverses interleaving before
assessing each block, so spare capacity in one block cannot cover
shortages in another. This is a local diagnostic. It does not change
generation, addressing, retry policy or the public feed.

For an older saved sender result, the same count is available without a
model call. Supply its full ordered plan, including failed placements.

```python
from workflows.pipelines.transport import sender_erasure_budget
from workflows.utils.transport_codec import TransportProfile

profile = TransportProfile.model_validate(sent["profile"])
budget = sender_erasure_budget(sent["frames"], profile)
shortfalls = [
    (row["stream_id"], index, -margin)
    for row in budget["streams"]
    for index, margin in enumerate(row["block_margins"])
    if margin < 0
]
```

### Optional second pass on deficient roster blocks

Set `repair_attempts_per_byte` in the sender options before calling
`encode_messages`. For the two-slot profile used in the
[paired study](../reports/2026-12-27-transport-repair-pilot.md), use

```python
options = SendOptions(
    max_frames_per_post=2,
    ranked_validation=True,
    max_retries=0,
    repair_attempts_per_byte=2,
)
```

By default the second pass is off. A positive value requires roster
addressing. The sender counts complete bytes after the ordinary pass
and works separately on each deficient codeword. A margin of −3 with
the settings above allows at most six extra placement attempts in that
codeword. Validation and any internal generation retries can involve
several model calls per placement. No receiver result enters this decision.

The sender fills bytes with a single missing half first, then considers
bytes missing both halves. It breaks ties by logical byte position, even
when blocks are interleaved. Each missing slot gets at most one extra
attempt using its original post, parent and topic. A failed attempt ends
work on that byte. The sender stops at the data threshold or when no
remaining gap fits the cap. A zero margin leaves no spare capacity to
correct an additional read error.

Inspect `sent["repair"]["before"]` for the first pass, `attempts` and
`accepted` inside `sent["repair"]` for the extra placements, and
`sent["erasure_budget"]` for the final margins. Accepted placements may
still leave an incomplete byte. The public format and receiver stay the
same. This option never duplicates an already accepted slot.

## Sizing and failure modes

- A visible reply's parent choice and decoded topic yield the recoverable
  selection bits. A packet needs `stream_bits + sequence_bits + fragment_bits`.
  Spare bits check the packet against its post ID. A four-bit fragment needs
  two replies for one byte. Losing either half loses that symbol.
- Inline addressing carries the whole sequence number. The number of
  frames **per stream** must fit in `2**sequence_bits`. Feed order and
  complete post deletions are immaterial to addressing. Recovery still
  depends on the number and distribution of lost bytes.
- Roster addressing uses the sorted IDs of all eligible posts and the low
  slot bits in the reply. Ranks must be identical at both endpoints. A
  post with zero surviving replies must still occupy its original place.
  Save `build_post_roster` before transmission to tolerate missing
  source posts. This indexes public posts, including unused posts, without
  identifying messages or individual replies. Supplying `post_roster`
  ignores posts outside that set. With no saved roster the receiver derives
  ranks from visible posts, so a missing source can shift subsequent
  addresses. There is at most one accepted reply per slot. The cap must
  allow all slots per stream.
- Both modes need the original parent order and topics. If comments have
  been inserted, reordered or edited, call
  `receiver.run_messages(feed, "sender", profile=profile, source_posts=original_posts)`.
  The receiver looks up a public source post by ID and uses only that
  snapshot for the parent positions and topic list. The live feed supplies
  the sender, body and parent link for each reply. A missing live reply
  stays missing even when a snapshot includes an older sender comment.
  A complete source panel also defines the roster. With partial snapshots,
  pass the original `post_roster` as well. This option requires saving
  the original thread data. Post IDs alone cannot correct a reordered tree.
- An optional `context_topic_bits=t` reserves a fixed width before choosing
  the parent. Both endpoints rebuild the first `2**t` topics with the
  existing deterministic parent-conditioned extractor. A short list is a
  failed placement. The CLI switch `--context-topic-bits 3` uses eight
  topics, including eligible related comments and a global fallback. It
  discards cached post-level lists at both endpoints. The API requires
  `context_weighted_v2` and `extractive_zero_kld` **angle generation**,
  the same sampling settings, and identical thread and research inputs.
  Reply generation still uses the model.
- The eight-byte header stores a format tag, length, optional batch count
  and CRC-32. The checksum covers the stream ID, header prefix and body.
  A multi-stream length shares 24 bits with the stream count. Checksums
  detect accidental corruption and do not authenticate a sender.
- With `k` data bytes, `r` parity bytes, interleaving depth `d` and
  body length `b`, there are `ceil((b + 8) / (k*d)) * d` codewords.
  Each costs `(k+r) * (8/fragment_bits)` replies. A codeword is at most
  255 bytes. Interleaving spreads consecutive byte losses across codewords
  and can increase final padding. No fraction of losses across a whole
  message guarantees recovery unless the bound holds in each codeword.
- Reed–Solomon decoding can repair up to `r` known byte erasures or mixtures
  satisfying `2*wrong_bytes + erased_bytes <= r` per codeword. Identical
  repetitions are ignored. Conflicting repetitions erase the slot. Corrupted
  routing bits can affect other slots or streams. An unexpected sequence,
  failed repair, invalid padding, invalid UTF-8 or failed integrity check
  prevents release of a partial message.
- Optional `compress=True` or `--compress` uses zlib for plain UTF-8 only
  when it saves complete frames. The compressed body includes a three-byte
  original length. Decompression checks the exact length and stream end.
  The source limit is 16,777,215 bytes, with tighter limits imposed by the
  layout, batch size and available posts. `--payload-file` accepts one
  local UTF-8 file per stream. Omit `--payload-bytes` for files with
  different lengths. If supplied, it checks each file's size exactly.
  Reading and writing preserve CRLF and non-ASCII text.
- `ranked_validation=True` applies the existing contextual gate first,
  then requests strict classifications in the same tie-break order used
  for accepted candidates. It stops at the first valid match. Diagnostic
  coverage of rejected drafts is smaller. Exhaustive validation remains
  available. `--structured-replies` asks the local server to enforce the
  original three-string output shape for generation only.
- Separately, `semantic_first=True` in `run_messages` or `--semantic-first`
  in the redelivery CLI tests a less expensive receiver. It starts with the
  highest combined semantic and lexical score per reply. If message repair
  and integrity checks fail, it requests strict model classifications for
  rejected packets. If the batch still fails, it requests them for the
  remaining usable replies. The report's `classification` field counts
  ranker and strict decisions and records the last stage reached.
  Correct messages can contain many wrong initial decisions. An early
  exit does not establish exact reply-level classification or discover
  a separate, unannounced stream that left no valid packet. Use the
  default strict receiver for model accuracy measurements. The optional
  receiver needs memory for the reply contexts until assembly completes.
- `reject_source_overlap=True` or `--reject-source-overlap` removes drafts
  that repeat the complete word sequence of a source comment or any eight
  consecutive words from it, ignoring case and punctuation. This may also
  remove legitimate quotes and common phrases. The receiver is unchanged.
  The analyzer reports the same overlap counts for generated replies and
  historical controls. It excludes each control's own text from its search.

## Integrity and performance of the original reference-based path

The original receiver can reconstruct a valid pointer stream from the
wrong shared dictionary. In a regression fixture, changing “noon” to “dawn”
in a source yielded a different message with a valid checksum over the
pointers. A changed dictionary can also make the pointers unreadable.

New dictionary messages use `multi_frame_text_crc32_v3`. Both ends need
the updated codec. The two version bits are `11`. The length covers the
compressed bits and a 32-bit CRC of the UTF-8 bytes those bits must
reconstruct. An outer CRC covers the versioned magic and that combined
body as ASCII bit digits. The count and length retain Elias-gamma coding.
Both checks must pass before the receiver releases the payload. If the
extra 32 bits would consume all compression savings, the sender selects
the literal form instead. These checks detect accidental errors and
provide no authentication.

Literal messages keep the existing `multi_frame_crc32_v2` layout. Old
pointer messages remain readable, with `integrity_status=encoded_bits_only`
and `integrity_verified=false`. A successful decode in that case requires
separate verification of the shared dictionary. The receiver reports
an unverified legacy stream when no checksum exists. The packet format
uses a separate message envelope and has no dictionary pointers.

The post-level planner sums known bit capacities and accounts for changes
in the encoded frame count. Parent-conditioned capacity depends on the
particular bits selecting each parent. Its planner tests candidate counts
in order. Once the variable count prefix is consumed, the remaining length,
payload and checksum bits are identical. Paths reaching the same next slot
and offset into that suffix share their later capacity calculations.
Only the chosen frame plan is materialized. The receiver indexes a post's
public comments once for consecutive references. It rejects ambiguous IDs
and joins unambiguous bit strings once. The existing ambiguity search
remains available.
The original batch CLI also accepts `--ranked-validation` and
`--strict-decode` to skip unnecessary classifications and reject a
receiver's fallback guesses.

See the [local experiment protocol](../reports/2026-12-26-transport-protocol.md)
for test conditions and known input limitations.
