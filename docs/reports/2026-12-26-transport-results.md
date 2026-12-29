# Multi-message transport on local LM Studio

## Scope of the results

Eleven completed packet trials recovered **24 of 24 assigned messages**
and 976 UTF-8 bytes. The sender emitted 1,706 of 1,888 planned replies,
and strict reception read all 1,706 correctly. There were no incorrect
payloads released in 23,100 simulated loss replays. Some masks caused
decoding failures. These are repeated measurements on selected material,
including the older news panel with repeated topic lists.

Two later transfers recovered all four files byte for byte. One used
uncompressed 1,024-byte and 64-byte files. The other used two 32 KiB
files that compressed to 3,098 bytes together. Each trial used one
placement per position and fresh reception on the emitted replies.
We report them separately. Neither contributed to the loss replays.
The uncompressed 32 KiB tests used deterministic topic lookup. The
protocol also describes optional follow-ups that did not run.

The 13 local batches therefore provide 28 correct deliveries of 20
distinct byte strings. They share selected contexts, sender checks and
the same model for reception. Only one batch used the two 32 KiB files.
These observations support the feasibility of the implementation under
the recorded settings. They do not measure an independent delivery
probability, cross-model reliability or success on a changing platform.

The implementation has two distinct paths. The original framing uses a list
of ordered references and cannot repair missing replies. The experimental
packet receiver finds streams in a shuffled feed from a known sender using
a shared profile. It uses no ordered reply references, sender-selected
topics, expected payload or private sender audit. Both paths depend on
reproducible post context.

The [experiment protocol](2026-12-26-transport-protocol.md) records the
sampling decisions and follow-up designs. The
[implementation guide](../reference/multimessage-transport.md) gives
commands, Python interfaces, formats and failure modes. All runs used
local snapshots. No social platform received any post or comment.

## What the local model trials measure

LM Studio served `prism-ml/bonsai-27b` on this machine. Generation used
temperature 0.7. Both strict classification stages used temperature zero.
An accepted reply had to pass the sender's context checks and reproduce
the requested topic in a model call. The receiver later classified the
visible reply independently. This tests repeatability of a single model
on the sender-selected subset. It leaves open how a different model or a
human would interpret the same replies.

The original natural-style pilot stopped on frame zero in six of six
attempts. A separate calibration tried three existing styles. Out of 48
cases per style, the natural, guided natural and anchored settings had
3, 4 and 42 accepted replies respectively. Each of those accepted replies
reproduced its topic in a fresh call. The later trials use the anchored
setting. Calibration used the older news inputs and informed that choice.
These results should not be pooled with the later trials.

The input audit found that 44 of 55 older news posts share their entire
ordered topic list with another post. There are only 16 distinct lists.
This makes those runs useful for stressing the implementation at high
reply counts per post, with little evidential value for relevance or
writing quality. The new preparation script selected 128 development,
1,280 main and 384 additional news threads with disjoint IDs. Across
these panels all 57,344 source quotes appeared in comments on their own
post after normalization. The topic lists came from the local extractive
pipeline. The replies themselves came from LM Studio.

## Uncompressed transfers on new threads

The two 256-byte files used 384 eligible threads and three interleaved
codewords each. Of 768 placements, 681 produced replies on 379 posts.
The receiver correctly read every emitted packet and repaired 45 missing
bytes in the first message and 42 in the second. Both payloads matched
the originals. There were 768 generation calls, 862 sender checks and
681 receiver classifications. This took 22,708 visible words to recover
4,096 source bits, or 0.180 source bits per generated word.

The remaining repair margin varied by block. Each entry below counts
complete two-message recoveries in 100 seeded masks on the fixed 681
receiver decisions. A post mask removes all sender replies on a selected
post. A burst removes consecutive emitted replies in generation order.
The rates refer to additional loss after the 87 generation omissions.

| Additional loss | Random replies | Entire posts | Burst |
| ---: | ---: | ---: | ---: |
| 5% | 100 | 100 | 100 |
| 10% | 100 | 100 | 100 |
| 15% | 90 | 89 | 100 |
| 20% | 8 | 18 | 33 |
| 25% | 0 | 0 | 0 |
| 30% | 0 | 0 | 0 |
| 40% | 0 | 0 | 0 |

This same run shows why a recovered file tells us little about the
writing. Eighteen generated replies repeated a complete source comment
after case and punctuation normalization. Among replies with at least
eight words, 228 of 674 generated replies shared an eight-word sequence
with an archived comment. The corresponding historical controls had
3 whole-comment matches and 24 of 549 longer comments with a shared
phrase, excluding self-matches. Generated and historical median lengths
were 32 and 17 words respectively. Longer texts have more opportunities
to match. The control matched the post and root versus nested status.

The four-stream trial used 40 other development threads. Each of four
16-byte files contained a different test case. They covered Arabic,
Chinese, an English line ending in CRLF and an emoji. The receiver
repaired 4, 5, 3 and 4 missing bytes respectively. All four saved files
matched byte for byte. Generation, validation and reception used 160,
169 and 144 model calls. Ten percent additional reply loss preserved all
four messages in 100 of 100 masks. At 20% the count fell to 98.
The messages were multilingual. The generated cover text was English.

## Two files of different lengths

The two uncompressed files contained 1,024 and 64 bytes of seeded
letters and digits. Each block carried 104 data and 40 parity bytes.
With the eight-byte header, the longer file occupied ten blocks and the
shorter one occupied a single block. Both streams had two slots per post.
The first 72 posts had positions for both streams, and 71 of them
carried accepted replies for both. The longer file continued alone.
The two studies shared 283 eligible posts, of which 274 carried
accepted replies in both this transfer and the 256-byte study.

The sender produced 1,427 of 1,584 replies on 712 posts. The receiver
repaired 143 missing bytes in the larger file and 14 in the smaller.
For 25 replies the second answer used different formatting for the
same topic number. For one other reply, the model chose a different
topic despite identical input and temperature zero. This changed byte
1,308 (zero-based) of the longer coded stream. That block used 20 of
its 40 parity bytes to correct one error and fill 18 gaps. The reply
had ten available bits, all used by the packet fields. Both saved
files were byte-identical to their originals.

The transfer used 1,584 generation calls, 1,791 sender checks and 1,427
receiver calls, for 4,802 requests. The replies contained 48,810 words.
Of 1,403 replies with at least eight words, 492 repeated an eight-word
sequence from an archived comment on the same post. Across replies of
all lengths, 28 matched an entire source comment after normalization.

## Two compressible 32 KiB files

The inputs were two different excerpts of request statistics. Each
contained 32,768 bytes of UTF-8 without prompt text. Repetition reduced
their combined 65,536 bytes to 3,098 bytes using zlib, including a
three-byte original length per file. Each eight-byte header and body
fit in 20 interleaved blocks of 81 data and 47 parity bytes apiece.
The same settings without compression would require 21 times as many
planned replies. The larger uncompressed case below used a deterministic
lookup for topic classification.

The sender produced 4,612 replies on 1,271 of 1,280 eligible posts.
On 1,246 posts the replies carried data from both streams. Of 5,120
planned positions, 40 had empty answers and another 468 produced no
accepted reply. Among those 468, no candidate reached model validation
at 123 positions. There were one, two or three checks at the remaining
65, 94 and 186 positions respectively.
The first file had 260 gaps and the second had 248. The most affected
block in each stream had 18 gaps. Across 161,799 visible words, 110
replies repeated an entire normalized source comment and 1,695 of
4,536 replies of at least eight words matched a phrase of that length.
This remains a substantial writing-quality limitation.

The receiver matched the original topic choice for 4,611 of 4,612
replies, including 109 answers that differed only in formatting. On
the other reply the model changed its choice from 10 to 4. The carrier
had eleven available bits and its one spare check bit rejected that
packet. This added one erasure to block 12 of the second file, which
already had 13 generation gaps. The receiver filled 260 and 249
erasures respectively. Neither stream needed correction of an unknown
byte error. Both 32,768-byte outputs matched the input files and the
input SHA-256 digests in the manifest.

| File | Body bytes | Replies emitted | Packets accepted | Receiver erasures | Bytes recovered |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 1,491 | 2,300 | 2,300 | 260 | 32,768 |
| Second | 1,607 | 2,312 | 2,311 | 249 | 32,768 |

There were 5,121 generation requests, 5,874 validation requests and
4,612 independent receiver calls to the same model, totaling 15,607.
The first and last logged requests were 14 hours 55 minutes apart.
This interval includes pauses and concurrent use of the machine. The
rate was 0.153 compressed body bits per visible word. Counting the
original repetitive input gives 3.240 source bits per word, a rate that
would depend heavily on the compression ratio of another file.

The server interrupted two requests. The first interruption occurred
after 4,785 placements. After reloading, the server's thinking mode was
active and the next 40 answers were empty. These positions stayed empty
after the previous setting was restored. With two alternating streams
and 20 blocks per stream, each block incurred one of these gaps.

The second reload interrupted a validation after 5,061 placements.
The continuation used the original three-candidate response from the
checkpoint after matching the model, temperature and both input strings.
It resumed the same validation prompt and sent `reasoning_effort=none`
on subsequent requests, leaving server-wide settings alone. The 5,120
unique placement records all have zero retries. The request counts
include one unsuccessful generation and one unsuccessful validation.

## What the overlap filter costs

These runs used the same two 16-byte messages. The stricter filter excludes
normalized whole-comment copies and any run of eight words shared with
the source thread. The loss columns count exact recovery of both messages
under independent masks of the emitted replies, out of 100 masks per cell.

| Condition | Emitted / planned | Draft calls | Whole matches | Eight-word matches | 5% loss | 10% loss | 20% loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 40 posts, 16 parity bytes | 77 / 80 | 90 | 3 | 26 | 100 | 100 | 100 |
| Same settings with filter | 53 / 80 | 116 | 0 | 0 | 52 | 13 | 0 |
| 56 posts, 32 parity bytes with filter | 84 / 112 | 153 | 0 | 0 | 100 | 100 | 100 |

All six assigned messages decoded before additional loss. In the middle
row, one stream already used 15 of 16 parity bytes. The last row used
14 of 32 in each stream. That run needed 362 model calls and 3,101 visible
words for 32 source bytes. Fresh draft sampling and the larger roster
changed individual assignments. This comparison cannot isolate the effect
of parity from those changes. Zero measured overlap is a direct consequence
of the filter. It does not show that the replies were accurate or fluent.

## Sensitivity to the shared text

In the original reference path, three live trials used historical text
deliberately suitable for dictionary coding. The 42-, 82- and 53-byte
messages took 11, 12 and 12 replies respectively. All three decoded exactly
with their original dictionaries. Editing the last alphabetic character
of each reference changed its pointer expansion. With the new checksum,
all three fresh receptions withheld the payload. This required 39 draft
requests, 52 validations and 70 receiver requests. These examples test
dictionary integrity. Their compression ratios depend on prior availability
of the message in the source text.

The initial post-level growth replay held all 77 model decisions fixed.
Adding a historical comment at the end of 29 of the 40 source threads
preserved all 77 packets. Inserting that same comment at the beginning
left 22 valid packets and neither message decoded. Resolving parent
positions from the original public snapshots restored all 77 packets and
both messages. Those 40 prepared files occupied 1,779,993 bytes before
filesystem compression. This illustrates the storage and synchronization
cost of freezing the selection context.

## Large, uncompressed transport with deterministic topic lookup

These tests use ordinary visible topic text as a lookup key. They exercise
the transport but give no estimate of real model quality or latency.

| Test | Source bytes | Planned replies | Source posts used | Loss | Result |
| --- | ---: | ---: | ---: | --- | --- |
| Original framing with ordered references | 32,768 | 43,711 | 14,571 | None, reversed feed | Exact |
| Roster, two replies per byte | 32,768 | 87,552 | 43,776 | 32 of 128 post pairs in each block | Exact |
| Roster, two streams, one reply per byte | 2 × 32,768 | 107,520 | 26,880 | 2,688 whole posts missing, shuffled feed | Both exact |

The last test uses the same packet profile as the compressed telemetry
trial. It removes 10,752 replies by withholding 10% of the posts and
retaining their public IDs. The receiver reconstructs both 32,768-byte
seeded alphanumeric messages from 96,768 remaining replies. This count
illustrates the publication burden of large uncompressed messages.

A separate randomized check used seed 282626 and 1,536 coded examples.
They recovered exactly with a combined 33,574 erased and 32,022 substituted
bytes distributed within the per-block correction budget. All 1,536 paired
cases with one more substituted symbol than the first block's parity
count were rejected. A decoder cannot generally promise
rejection of every error pattern beyond its correction bound.

## Correctness findings

- In the original dictionary format the checksum covered pointer bits. A
  reproducible source edit from “noon” to “dawn” returned the wrong meeting
  time while the receiver still reported verified integrity. New pointer
  streams include a checksum of the reconstructed UTF-8 bytes. The changed
  fixture now yields no payload, and the original source still decodes. Old
  pointer streams are marked `encoded_bits_only`. The new check costs 32 bits
  plus any increase in length coding. Both endpoints need the new reader.
- Original successive sends reused comment IDs. The sender now creates
  distinct IDs and both sides remove prior sender replies before deriving
  selection indices. The reference receiver rejects ambiguous post and
  reply IDs. It still needs the proper ordering for each message.
- Parent IDs such as `a_1`, `b_1` and `1` used to collide. In a reproduction
  a single reply was inserted three times. Only the platform's `t1_`
  comment prefix is treated as an alias now. Insertion copies the path to
  the chosen parent once.
- A roster computed only from currently visible posts can shift indices
  after deletion. Saving the eligible post IDs before transmission lets
  the receiver leave missing slots empty. This costs shared state and
  requires the same context on surviving posts. Inline sequence numbers
  are an alternative when there is no shared roster.

## Planner and validation measurements

The parent-conditioned planner used to reconstruct earlier choices for
every possible frame count. A fixed synthetic resolver produced identical
plans and failure results in 178 comparisons, covering 109 feasible and
69 insufficient cases. At 8,192 input bits the planner produced the same
1,508 frames in 0.242 seconds after the change, versus 109.271 seconds
before it. Resolver accesses fell from 1,137,786 to 2,070. The number of
distinct resolver inputs stayed at 2,070. A 262,144-bit plan took 5.55
seconds and yielded 47,668 frames. These are single local measurements
of planning alone with a deterministic stand-in for dictionary creation.

On the preliminary 16-byte run, a replay with the exact logged prompts
and answers gave identical decisions for all 65 placement attempts that
produced candidate lists. Four more attempts had no usable list. Checking
context first and stopping after the highest-ranked strict match took 69
validation calls from the log instead of 195. The associated input-token
counts were 91,087 and 256,692. These are conditional savings on recorded
answers. They do not measure a new run's wall-clock speed.

The first seven completed packet trials also permit a replay of a cheaper
receiver. The top semantic and lexical match agreed with the fresh model
on 471 of 581 replies. Alone it recovered 8 of 14 messages. Using the
logged model answer for each rejected packet parse raised this to 12.
In the split-symbol archive trial, 27 wrong choices were valid packets
and neither message decoded at this stage. The optional receiver therefore
also tries strict classification of the remaining replies when the earlier
stages fail. These seven trials informed its design.

## Receiver cost with new classifications

The optional receiver recomputed the semantic shortlist from the public
replies in a separate process. It had no access to the first run's
classifications or targets. Each trial shuffled the feed, removed sender
reply IDs and timestamps, and used no additional deletions. The call
counts below cover reception only. All sending and validation costs
remain. A zero in the optional column still requires local MiniLM
embeddings, lexical scoring and error correction.

| Trial | Strict calls | Optional calls | Last stage | Exact files |
| --- | ---: | ---: | --- | ---: |
| Archive, shared roster | 72 | 10 | Reclassify rejected packets | 2 / 2 |
| Archive, four-bit fragments | 126 | 126 | Strict on all replies | 2 / 2 |
| Four UTF-8 files | 144 | 0 | Local ranking | 4 / 4 |
| Clean 256-byte pair | 681 | 0 | Local ranking | 2 / 2 |

On the 256-byte trial the first pass rejected 31 packets and corrected
48 erroneous bytes among the rest. The strict receiver had no such
mistakes. In the four-file trial the corresponding counts were 15 and
6. This is a trade between model calls and remaining repair capacity.
The early exit depends on the message checks and can use considerably
more of the available parity. The two archive conditions informed the
design. The four-stream and 256-byte conditions completed after the
receiver algorithm had been specified.

## Reproduction

Run from the backend root with the repository's locked dependencies.
The snapshot test needs the local archived inputs. The large tests
explicitly enable deterministic topic lookup with no live model calls.

```powershell
$env:RUN_LARGE_TRANSPORT = '1'
$env:RUN_SNAPSHOT_TRANSPORT = '1'
uv run --locked python -m pytest -o addopts="" -q --tb=short -rs
uv run --locked pyright
```
