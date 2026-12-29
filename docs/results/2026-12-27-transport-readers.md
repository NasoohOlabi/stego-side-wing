# Reading the same replies with two models

The four initial batches gave the two readers the same file outcomes.
The [extension to all 30](../reports/2026-12-27-transport-luna.md)
changed that picture. On the same short-file sends, the local reader
recovered both files in **19 of 30 batches** and the hosted reader
in **8 of 30**. The second reader also recovered the two compressible
32 KiB files from December 26. It needed more error correction to do so.

## What changed

Bonsai 27B generated the replies, screened its own candidates with a
strict topic check and made a fresh reading of every accepted reply.
GPT-6 Luna at high effort read the same replies through the signed-in
Codex CLI. It saw the offered topic choices and the text. It had no
access to the sender's target choices, message files, IDs, local answers
or assembler. The original anonymized archive received additional masking
for links, handles and contact patterns before hosted inference. All
joining, packet interpretation, error correction and byte comparisons
ran locally. Nothing was posted to a forum.

The hosted assessment groups questions and uses service-controlled
sampling. The models differ in their prompts, batching and exposure to
the selection process. This experiment measures the effect of replacing
the complete reading procedure. It cannot attribute the difference to
model quality alone.

## Short files

Each of the 30 batches had two eight-byte files. All 2,727 generated
replies were graded, in 181 hosted requests. The reassessment included
the original four panels exactly once. Each incoming choice was matched
to its own shuffled question, then restored to its occurrence in the
public feed. Six repeated inputs produced no conflicting answers.
An independent rescore reconstructed the masked questions and the
shuffled public feed and reproduced every file outcome.

| Archive | Same topic | Bonsai pairs | Luna pairs | Bonsai files | Luna files |
|:---|---:|---:|---:|---:|---:|
| News | 1,333/1,459 | 15/15 | 8/15 | 30/30 | 22/30 |
| JavaHelp | 1,021/1,268 | 4/15 | 0/15 | 16/30 | 0/30 |
| Combined | 2,354/2,727 | 19/30 | 8/30 | 46/60 | 22/60 |

Only Bonsai recovered both files on 11 panels. On eight both readers
succeeded, and on 11 neither returned the complete pair. Switching to
Luna cost 24 individual files and gained none. Neither procedure released
an incorrect file. The 95% Wilson interval for Luna's complete-batch
proportion is 14.2–44.4%. This is a descriptive reference on the same
30 panels. The two sets of readings are paired.

The hosted text or at least one offered topic changed under masking on
909 questions. Choices matched on 759 of those and on 1,595 of the
other 1,818. Masking was more common on JavaHelp (610/1,268) than news
(299/1,459). Those subsets have different content and were not randomized.

### Where reconstruction failed

After assembly, re-encode the assigned file to check the value of every
unambiguous byte. A missing or conflicting half erases the entire byte.
A wrong but complete byte needs two units of parity. There are 12 parity
bytes per file. The last three columns partition the 60 files.

| Reader | Plausible packets | Erased bytes | Wrong complete bytes | Exact | Fewer than 16 complete bytes | Enough complete bytes, too many errors |
|:---|---:|---:|---:|---:|---:|---:|
| Bonsai | 2,721 | 545 | 3 | 46 | 14 | 0 |
| Luna | 2,503 | 705 | 90 | 22 | 25 | 13 |

In the local reading, every failure was already short of complete bytes
when the sender finished. A sender-side check alone would miss the
additional losses under the other reader.

### Four paired controls

These comparisons use batches 00, 13, 25 and 14 only. Both readers
recovered two pairs and four files originally. They agreed on the topic
of 200 of 448 ordinary replies and 161 of the 186 original and shortened
replies in the editing test. Neither reader released a file from
ordinary replies alone.

| Condition | Bonsai pairs | Luna pairs | Bonsai files | Luna files |
|:---|---:|---:|---:|---:|
| Fresh original classification | 2/4 | 2/4 | 4/8 | 4/8 |
| Shortened replies | 2/4 | 1/4 | 4/8 | 3/8 |
| One ordinary reply per post added | 2/4 | 0/4 | 4/8 | 1/8 |
| Two per post added | 0/4 | 0/4 | 2/8 | 1/8 |
| Four per post added | 0/4 | 0/4 | 2/8 | 0/8 |

On the 93 editing pairs, the local model changed zero decisions when
rereading an unchanged reply and 25 after shortening. Luna changed eight
on rereading and 20 after shortening. The fresh original provides the
paired reference for truncation.

### Additional placements on the same transfers

The [exploratory second pass](../reports/2026-12-27-transport-repair-pilot.md)
made 49 additional attempts on the 11 deficient panels. The sender
accepted 27 new replies. Those replies reached ten of the panels.
The same reader as in the original transfer classified each new input.
An independent audit combined the old and new decisions and reproduced
every output, including the seven additional local files.

| Reader | New topic choices matching the target | Pairs before | Pairs after | Files before | Files after | Incorrect files after |
|:---|---:|---:|---:|---:|---:|---:|
| Bonsai | 27/27 | 19/30 | 24/30 | 46/60 | 53/60 | 0 |
| Luna | 21/27 | 8/30 | 8/30 | 22/60 | 22/60 | 0 |

Both readers kept every file that they had recovered on the first pass.
Of seven files still missing on Bonsai, four remained short of bytes
at the sender. Two more lost a necessary byte during reading. One
had enough complete bytes but a substitution exceeded the remaining
correction capacity. The original gaps had hidden a wrong half until
the second pass completed the byte. The decoder rejected that file.

The second pass reduced erasures from 545 to 519 for Bonsai and from
705 to 683 for Luna. Wrong complete bytes changed from 3 to 4 and
from 90 to 96 respectively. Under Luna, 25 files still lacked 16
complete bytes and 13 had too many errors. The sender's stopping rule
did not include any allowance for a changed receiver. This limits the
evidence for the intervention to the tested reading conditions.

## Two 32 KiB files in one archived send

This [December 26 transfer](../reports/2026-12-26-transport-results.md)
used two repetitive UTF-8 files. Compression reduced their 65,536 bytes
to 3,098 bytes before framing. The receiver used one reply per encoded
byte and 20 interleaved codewords per file. Each codeword had 81 data
bytes and 47 parity bytes. The two files used 5,120 planned slots and
4,612 emitted replies across 1,271 posts.

Luna read all replies in 80 requests. Masking changed at least one field
for 966 questions. The two readers chose the same topic 4,310 times.
Under Luna, 203 previously valid packets failed the checks, one
rejection became valid, and 98 other valid packets changed. Replaying
the old choices on public inputs reproduced every original observation.
Both readers recovered the two complete files with matching bytes and
input digests.

| Reader | First file erasures | Second file erasures | Corrected bytes, first / second | Least remaining parity in any block |
|:---|---:|---:|---:|---:|
| Bonsai | 260 | 249 | 0 / 0 | 29 |
| Luna | 364 | 347 | 54 / 45 | 10 |

This is one send read twice. The [uncompressed 32 KiB check](../reports/2026-12-26-transport-results.md#large-uncompressed-transport-with-deterministic-topic-lookup)
used synthetic carriers and deterministic topic lookup.

### Additional loss on exactly the same replies

Numbers within each cell give complete recoveries for **Bonsai / Luna**.
Random replies and random active posts each use 1,000 masks per level.
A post removes all its emitted replies. Bursts use every legal start
in emission order. Adjacent starts overlap. The original
[loss analysis](2026-12-27-transport-archive-loss.md) gives details for
Bonsai and a second, unequal-size transfer.

| Removed | Random replies | Random posts | Consecutive replies | Burst starts |
|:---|---:|---:|---:|---:|
| 5% | 1,000 / 995 | 1,000 / 995 | 4,382 / 4,382 | 4,382 |
| 10% | 1,000 / 590 | 1,000 / 628 | 4,152 / 3,292 | 4,152 |
| 15% | 998 / 19 | 999 / 12 | 3,921 / 0 | 3,921 |
| 20% | 719 / 0 | 803 / 0 | 3,691 / 0 | 3,691 |
| 25% | 0 / 0 | 14 / 0 | 2,761 / 0 | 3,460 |
| 30% | 0 / 0 | 0 / 0 | 0 / 0 | 3,229 |
| 40% | 0 / 0 | 0 / 0 | 0 / 0 | 2,768 |

The assembler released no wrong file. Each reader faced the same
39,603 removal patterns. A second implementation generated masks as
bit sets, applied each one to both ordered feeds and reproduced the
per-file and complete-pair totals for all 21 conditions. In every case
where Luna recovered both files, Bonsai recovered both under the same
mask. These trials measure sensitivity to additional
loss on one particular transfer. They do not sample new senders or
new conversations.

### Counting the subsets within the correction bound

For one block let **c** denote correct bytes and **e** erroneous bytes
before further removals. Each accepted reply in this archive has a
unique byte address. The block starts with 128 − c − e erasures. Removing
**x** correct and **y** erroneous bytes changes the correction cost to

```text
128 − c − e + x + y + 2(e − y).
```

This cost is at most 47 exactly when x − y ≤ c − e − 81. Dropping an
incorrect byte can actually help. It replaces a substitution with an
erasure. For each permissible x and y, count C(c,x) C(e,y) subsets at
degree x + y. Multiply the 40 block polynomials and include the binomial
polynomial for all rejected replies. Divide the coefficient at degree
k by C(4612,k). This gives the exact fraction of uniform k-reply deletion
sets **inside the sufficient bound**. It does not model loss of entire
posts or adjacent replies.

At 461 lost replies (10%), this fraction was 99.99994% for Bonsai and
60.88% for Luna. The largest removal count with at least 95% of possible
subsets inside the bound was **811 replies (17.58%)** for Bonsai and
**309 replies (6.70%)** for Luna. These are conditional coverage
thresholds for the saved decisions, separate from confidence intervals
for independent transfers.

The bound and the decoder need separate reporting. At 10% uniform loss
589 of the 1,000 sampled Luna subsets lay inside the bound. The decoder
recovered 590. On zero-based draw 409, block 1 of stream 0 contained
40 erasures and four wrong bytes. Its cost was 48 with 47 parity bytes.
The decoder still restored the entire original block, confirmed by a
direct byte comparison. See the [reproduction commands](../reference/transport-validity.md#reproduce-the-separate-luna-assessments).
