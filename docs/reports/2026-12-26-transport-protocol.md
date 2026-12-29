# Local multi-message experiment protocol

The engineering question is whether several interleaved messages can be
recovered from visible replies when generation fails, comments disappear,
or the model selects the wrong topic. This is a local development experiment.
There is no platform posting, live social feed, independent human judgment,
or ZLG comparison.

## Decisions made before the main trials

At 05:02 UTC on December 26 the six historical-path attempts were complete.
All six failed on their first frame under the natural prompt with one retry.
Exploratory calibration of three existing styles and the first 16-byte news
pilot were still running. At the checkpoint, 38 of 44 anchored calibration
cases had generated an accepted reply and recovered its topic in a separate
call. The natural and guided styles had 3 of 45 and 4 of 44 respectively.
This motivated the use of the existing anchored style for the main trials.
The development pilot used exhaustive validation and a sampled 16-topic list.
The main trials use ranked strict validation. No prompt templates were edited.

LM Studio serves prism-ml/bonsai-27b at 127.0.0.1 port 8081 with an 8,192
token window. Generation uses temperature 0.7 with a 520-token completion
limit. Validation and independent reception request temperature 0 and
64 completion tokens each. The sender selects an exact, context-approved
candidate. The receiver makes a fresh strict classification from public text
and the agreed angle list. A checker joins private targets after reception.
The same model serves both endpoints. Temperature zero does not establish
determinism or external validity.

The primary outcome is exact recovery of every assigned message. Report
attempted placements, emitted replies, rejection and misclassification
counts, exact messages, recovered UTF-8 bytes and incorrect accepted payloads.
A zero-output or partial run remains a failure for the assigned batch.
Separate incomplete runs from completed runs if a compute boundary intervenes.
Repetitions reuse source posts. They are repeated measurements, not new
independent post clusters.

| Trial | Messages × bytes | Data + parity bytes per block | Blocks per message | Reply bits | Eligible posts | Max replies per post per stream |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Preliminary news pilot | 2 × 16 | 24 + 8 | 1 | 14 | 20 | 2 |
| Archive, shared roster | 2 × 16 | 24 + 16 | 1 | 9 | 40 | 1 |
| Archive, inline addresses | 2 × 8 | 16 + 16 | 1 | 11 | 25 | 3 |
| Held-out news, 32 | 2 × 32 | 40 + 20 | 1 | 15 | 11 | 7 |
| Held-out news, 64 | 2 × 64 | 72 + 36 | 1 | 16 | 11 | 11 |
| Held-out news, 256 | 2 × 256 | 88 + 40 | 3 | 18 | 10 | 42 |

These are storage bytes of seeded alphanumeric text. The 8-byte archive
condition splits each symbol over two replies. The shared-roster condition
uses two distinct stream IDs and one slot per stream per eligible post.
It permits one generation retry per placement. The inline conditions allow
up to three distinct post placements per frame without retrying that post.
The 256-byte run interleaves three codewords. The 64-byte news run uses a
deterministically sampled set of 64 topics. Other main trials use full topic
lists. The high-density assignments are stress tests, not plausible estimates
of account behavior on a public platform.

The news selection excludes the union of posts used by the calibration,
the 16-byte development pilot and the six first-frame baseline attempts.
The 34 excluded IDs and exact input digests are recorded in run manifests.
Holdout refers to the current experiment only. The archive trials use the
previously prepared AskReddit and NoStupidQuestions panel. They are separate
experiments from the historical locked paper runs.

## Loss and behavior analysis

Replay the fixed independent receiver decisions with 100 seeded masks at each
of 5, 10, 15, 20, 25, 30 and 40 percent. Drop a rounded count of individual
replies, a consecutive run in generation order, or all sender replies from
a rounded fraction of participating posts. For the last case the original
source snapshot remains available. Reassembly uses only surviving observations.
These conditional replays do not constitute new model trials.

Summarize repetition, lengths, parent word overlap and thread switching.
Draw historical controls from the same post and root versus nested status
without replacement. Separately describe account histories with at least
five usable comments in the represented snapshots. Account histories are
incomplete. Generator completion intervals measure machine activity and are
not estimates of human posting cadence.

The large-scale tests are separate from live inference. A seeded 32 KiB
synthetic transport exercises all sender and receiver stages with a
deterministic topic lookup. Independent erasure calculations describe a
specified loss model and are reported separately from seeded decoder tests.

## Input audit and extra experiments

At 05:12 UTC a review of the first pilot found off-topic generated replies.
In the 55 prepared news inputs, 44 post IDs share a complete ordered list of
category, source quote and tangent triples with at least one other post.
There are just 16 distinct lists across the 55 IDs. This is consistent with
the [earlier research-cache warning](2026-08-08-current-research-state.md).
The older news runs can test transport despite the input problem. The
exclusion rule guarantees disjoint post IDs only. **They cannot establish
independence of topics, relevance, or natural writing.** The 100 archive posts
had 100 distinct lists. Reproducing the old news stress trials now requires
an explicit `--allow-reused-angles` flag. The live runner checks for exact
reuse before subsampling. Unique lists alone do not establish relevance.

The added development panel uses 128 separate news threads. The main panel
uses 1,280 further threads, excluding the development and 55 older post IDs.
Both are drawn from `datasets/news_cleaned` by `prepare_transport_posts.py`.
Only title, thread metadata and up to 127 usable comments in tree order are
retained. Summaries and search results are excluded because some summaries
contain failed processing messages. The repository's deterministic sentence
extractor supplies up to 32 topic choices from comments on the same thread.
All transmitted replies are generated by the model. The first development
run repeats the archive 16-byte design on 40 of the rebuilt posts.

### Large local test specified at 05:27 UTC

Each input is the first 32,768 bytes of a different trial's request statistics,
in chronological order. The sources are the completed preliminary 16-byte news
pilot and the completed 16-byte archive roster run. The nine fields are role,
success, elapsed milliseconds, prompt tokens, completion tokens, finish reason,
model, HTTP status and error kind. The final row may be partial. No padding
or repetition was used to reach the size. These are highly compressible
UTF-8 excerpts. Their source SHA-256 values are
`b6012e1b0b7f54ffc39304ec416c1e1d5898ee48e73c78c94fa5e74686368075` and
`2dab732808265fce8f0ee51ee3cc59500ebb0f8e333d1ea142be0a39ee715fa2`.

The proposed transfer uses the same fixed 1,280-post roster for both
messages, two slots per post per stream, one stream bit and one slot bit.
The messages have compressed body lengths of 1,491 and 1,607 bytes, including
three bytes for the uncompressed length. Each gets an eight-byte header and
twenty interleaved codewords of 81 data and 47 parity bytes. This gives
2,560 planned replies per message. The same profile would need 53,760
replies per message for uncompressed inputs, exceeding this roster.
Use one attempt per placement, strict ranked validation and the original
anchored prompt. LM Studio constrains generation to an array of exactly
three strings. A six-call exploratory retry of malformed drafts returned
six arrays with the original prompt hashes. Classifier requests are unchanged.
Check the recovered files against the original bytes and report failures.
The development rehearsal uses exact topic lookup and is excluded from
all model outcomes. This test cannot establish uncompressed 32 KiB live throughput.

### Exploratory writing evaluation

Use the existing templates and the same local model for exploratory scoring.
Match a generated reply only to an available historical reply under the
same parent on the same post. Sample without replacement, taking one pair
per eligible post before a second, up to 64 pairs per run. Present each
pair in both orders without source labels. Report stable preferences,
ties, changes of preference and invalid responses. Separately score each
candidate for relevance and writing on the existing 1 to 5 scales.
These are judgments from the generating model. They cannot establish
human preferences. Some archive snapshots have no author fields. Rebuild
parent links from their trees and exclude them from account-level controls.
The pilot judge's full saved turns are reparsed after adding support for
a single JSON code fence, checking every input and model against the log.

### Additional tests specified at 06:05 UTC

The full main panel has 1,280 distinct ordered topic lists. In all 40,960
cases the source quote occurs in a comment on its own post after the
project's Unicode and whitespace normalization. The corresponding counts
are 4,096 of 4,096 on the development panel and 12,288 of 12,288 on an
additional 384 posts. This checks quote provenance. It does not assess
whether a generated reply makes sense under the selected parent.

- Repeat the development roster trial with the same 40 posts, seed 1806
  and messages. Rebuild eight topics from the selected parent using the
  existing deterministic context-weighted extractor at both endpoints.
  Keep the original anchored prompt. The change in topic width also changes
  the number of spare check bits and the selected parents.
- Use 40 other development posts, seed 31415, for four simultaneous
  16-byte UTF-8 streams. Include Arabic, Chinese, a CRLF and an emoji.
  Use two stream bits, 24 data and 16 parity bytes, one slot per stream
  per post and a single generation attempt with structured replies.
- For a low-density uncompressed 256-byte trial, exclude all earlier news
  panels. Select 384 threads using seed 44702 and a minimum capacity of
  nine bits. Keep the two payloads, three interleaved codewords, 88 data
  and 40 parity bytes and seed 2026 of the earlier high-density design.
  Use one roster slot per stream per post, a single generation attempt
  and structured replies. Multiple conditions change between designs.
- Independently reclassify public replies after removing the source
  snapshots and replies on 12 participating posts of the archive roster
  trial and two participating posts of the inline 32-byte trial. Remove
  eight from the parent-conditioned trial and, if time permits, 128 from
  the main 32 KiB trial. Use seed 4181 and withhold the original sender
  reply IDs and times. The roster receiver keeps the original set of
  eligible post IDs. Inline addresses require no such set.

### Original framing follow-up specified at 06:09 UTC

The original CRC path needs ordered references and stops on a failed frame.
Use the remaining 48 development posts in three batches of 16 with seed
9217. Send two 16-byte alphanumeric messages in succession on each batch.
Decode each completed message after both sends, with its own references.
Repeat with the same posts and payloads under frozen 32-topic lists and
parent-conditioned lists of up to eight topics. Allow two frames per post
per message, two retries per frame, structured replies, ranked validation
and strict reception. Count all six assignments per condition, including
incomplete sends. The initial six natural-style failures used other posts,
payloads, generation settings and retry budgets. They are separate pilots.

### Source overlap follow-up specified at 06:18 UTC

The development roster run produced 77 replies. Three had the same
case-folded word sequence as an archived comment and 26 contained a
contiguous eight-word sequence from the thread. Case and punctuation
differences do not count as new words. A quoted phrase or a common
expression can match. Neither observation establishes intent.

Repeat that design with `--reject-source-overlap`, which excludes
whole-comment duplicates and eight-word matches before validation.
Keep the same posts, seed, prompt, absence of a generation schema, retry
budget and payloads. Treat this as a fresh generation trial. For a paired
check, retain only the original first generated draft set at each of the
80 placements, verify the recorded prompt hashes and give both conditions
the same draft sets with zero retries. Share a fresh strict validation
decision only for identical classifier requests at the same placement.
Receive each feed separately with fresh model calls. Compare ordered
frame outcomes and message recovery. The reused drafts and input threads
make these conditional experiments.

All run summaries now also count word overlap between historical controls
and other historical comments on their own post, excluding self-matches.
Each reported count concerns replies, regardless of how often the phrase
appears in one reply. The draft filter is optional and disabled by default.

### Dictionary integrity follow-up specified at 06:31 UTC

A deterministic test exposed a limitation of the original CRC. Two source
texts of equal length could assign different meanings to the same pointers.
The [implementation guide](../reference/multimessage-transport.md) describes
the new text checksum. For a live check, draw 48 development posts in
three batches of 16 with seed 556. Use the first eligible ASCII comment
of 40 to 128 bytes from the first thread of each batch as the message.
These deliberately selected pointer-compression examples are separate
from transfers of arbitrary bytes. Try up to two frames per post and
three retries, using anchored structured generation and strict ranked
validation. For every completed send, receive with the original snapshot,
then with the last alphabetic character of the source comment changed,
leaving the public reply and topic list fixed. Check before generation
that the same pointers alone produce the changed text. A drifted decode
must withhold the payload. Both receptions use fresh local model calls.

### Thread growth follow-up specified at 06:42 UTC

The rebuilt 40-post panel has 29 threads with at least one usable
top-level comment outside the bounded snapshot. On those threads, take the
first such root in the stored source order and withhold its descendants.
Compare the original snapshot, one added root at the end and the identical
root at the front. Repeat for the original post-level and parent-conditioned
16-byte trials with fresh strict reception, shuffled posts and replies, no
original sender reply IDs or timestamps, and a fixed post ID roster.
Preserve the frozen topics for the post-level trial. For parent-conditioned
reception retain the same extractor and allow the topics to change with the
thread. Use all 40 posts in each case. The perturbation is a controlled
ordering change drawn from archived text. These are not observations
of how a live service actually orders later comments.

### Repair margin follow-up specified at 06:43 UTC

The source-overlap filter left 53 of 80 planned replies and used 15 of
16 parity bytes in one stream. Both messages decoded but only 13 of 100
conditional 10% reply-loss masks preserved both. In an exploratory follow-up,
keep the same two messages, filtering, retries and generation settings.
Increase parity from 16 to 32 bytes and take 56 posts instead of 40 from
the same seed-1806 source ordering. This adds 32 planned replies across
the two messages. Sorting the enlarged roster changes some assignments.
Measure whole-message recovery, source overlap and the same loss curves.
Do not treat the additional posts as independent of other development runs.

### Frozen source follow-up specified at 07:12 UTC

A replay of the post-level development trial used unique hashes of the
reply, topic list and strict flag to look up all 77 recorded classifications.
Prepending one comment to each of 29 threads invalidated 55 packets.
Appending the same comments invalidated none. No additional inference was
used to select the follow-up.

Add a fourth condition to each thread growth trial. Use exactly the live
feed from the prepend condition. Supply the original public source posts
separately, without sender replies or references. Read the current sender
replies only from the changed feed and reconstruct parent positions and
topics only from the earlier snapshot. Test this with fresh local receiver
calls under both topic selection methods. Report the cost of retaining the
source files. This is a shared-context experiment. It presumes that both
endpoints can recover the same original snapshots.

### Receiver cost follow-up specified at 07:18 UTC

The first seven complete packet trials logged 581 receiver requests.
In 471 cases the existing combined semantic and lexical ranker put the
strict model's choice first. Replaying only those first choices recovered
eight of 14 messages. Replacing failed packet parses with the corresponding
logged decisions raised that total to 12 of 14. These trials informed the
design and are development data.

For a separate optional receiver, classify by the first ranked topic,
assemble and check all messages, retry rejected selections with strict
model calls if needed, then classify the remaining replies strictly if
the batch is still incomplete. Count first choices, strict calls, verified
messages, incorrect releases, failures and the stage at which the receiver
finished. Never use a target, sender validation, original reply ID, or
expected stream count to choose a stage. The primary experiment continues
to use strict model calls for every visible reply.

Evaluate the optional path on the 40-post historical archive and the
split-symbol inline archive as development checks. Use the four-stream
UTF-8 and 384-post uncompressed 256-byte trials for subsequent checks.
Also test the large compressed trial if completed. For each, reconstruct
the public feed from scratch with seed 4181 and no extra post loss.
Remove sender reply IDs and timestamps. Use new model turns wherever
needed. Verify against original files only after reception.

### Unequal lengths specified at 07:28 UTC

If sufficient time remains for both full reception and the large
redelivery, use a separate two-message batch with a 1,024-byte file and
a 64-byte file. Generate both from the same Python `Random(1024064)`
instance by sampling letters and digits with replacement in that order.
Disable compression. The original hashes are
`9ec7678255d4826a5c46b4becd5222371e32a89a68c591740e7e3ffd76f3f987`
and `f0e84512c13d976f1372ffe25032272eb3233696bcd0aab17a81c2922de6cb8e`.

The 720-post panel uses seed 2601, minimum capacity ten bits, 32 topics
and at most 127 comments. It excludes the 1,280 most heavily used main
posts and the 55 older news posts. It shares 120 threads with development
and 283 with the extra panel, leaving 317 new IDs. All 23,040 normalized
quotes occur on their own thread. Use two slots per post per stream,
104 data and 40 parity bytes per block and interleaving depth one.
This allocates 1,440 and 144 replies respectively. Select seed 1024064,
one placement, no retries, anchored structured generation and strict
ranked validation. The short message ends after the first 72 posts,
leaving only the long stream on the remaining 648 posts. Check both file
hashes separately and apply the same loss analysis.

### Ordinary sender activity specified at 11:08 UTC

A sender may contribute comments unrelated to either message. Reuse
the 29 held-out historical roots from the thread growth test and assign
them the local test sender identity in memory. Keep the parent links,
remove timestamps and IDs, and preserve the original source contexts.
Run a negative control with just these 29 comments and a mixed condition
with these comments plus the original delivered replies. Use the same
40 development posts, first with frozen post-level topics and then
with parent-conditioned topics. Make fresh strict calls for every visible
sender reply in both conditions. Use a fixed shuffle, seed 4181.
Count accepted packets, conflicting addresses, exact messages and any
incorrect payload released. This tests a specific set of root-level
comments. It does not estimate the population false-positive rate.
