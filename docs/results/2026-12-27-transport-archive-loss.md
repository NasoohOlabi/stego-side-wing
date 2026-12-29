# Loss of replies on two archived transfers

These two [December 26 sends](../reports/2026-12-26-transport-results.md)
survived the original receiver. Each row below starts from those saved
decisions, including any earlier gaps or bad classifications. The
[loss plan](../reports/2026-12-27-transport-loss-extension.md) fixes the
rates and masks. Across both transfers the assembler processed **61,530
loss patterns** and released no incorrect file. There are only **two
underlying transfers**. The counts measure sensitivity to additional
loss on those particular feeds.

The [alternate reader check](2026-12-27-transport-readers.md) applies
the same masks to the 32 KiB transfer after replacing its reader with
GPT-6 Luna. Its counts overlap this experiment.

## How to read the tables

A success means that the receiver released both original files byte for
byte. Random replies and random active posts each use 1,000 uniform
subsets per row. A post loss removes every emitted reply under that
post. The number of replies removed by post loss varies. Its mean is
shown in parentheses. A burst removes consecutive **emitted** replies
in send order, omitting failed attempts. The last column covers every
possible start without wrapping. Adjacent windows overlap.

### Two compressible 32 KiB files

Compression reduced 65,536 bytes to 3,098 bytes including the two length
fields. Of 5,120 planned slots, 4,612 emitted replies on 1,271 posts.
The receiver rejected one. The two streams started with 260 and 249
missing bytes respectively. Each used 20 interleaved blocks of 81 data
bytes and 47 parity bytes.

| Extra loss | Replies removed | Random replies | Random posts (mean replies lost) | Consecutive replies |
|---:|---:|---:|---:|---:|
| 5% | 231 | 1,000/1,000 | 1,000/1,000 (232.3) | 4,382/4,382 |
| 10% | 461 | 1,000/1,000 | 1,000/1,000 (460.5) | 4,152/4,152 |
| 15% | 692 | 998/1,000 | 999/1,000 (693.0) | 3,921/3,921 |
| 20% | 922 | 719/1,000 | 803/1,000 (921.5) | 3,691/3,691 |
| 25% | 1,153 | 0/1,000 | 14/1,000 (1,153.4) | 2,761/3,460 |
| 30% | 1,384 | 0/1,000 | 0/1,000 (1,382.5) | 0/3,229 |
| 40% | 1,845 | 0/1,000 | 0/1,000 (1,843.6) | 0/2,768 |

### Uncompressed 1,024-byte and 64-byte files

The sender emitted 1,427 replies on 712 posts. The receiver started
with 143 and 14 missing bytes and corrected one substituted byte on the
larger file. Its ten blocks were consecutive. The smaller file occupied a
single block. Each block carried 104 data bytes and 40 parity bytes.

| Extra loss | Replies removed | Random replies | Random posts (mean replies lost) | Consecutive replies |
|---:|---:|---:|---:|---:|
| 5% | 71 | 1,000/1,000 | 1,000/1,000 (72.1) | 3/1,357 |
| 10% | 143 | 925/1,000 | 805/1,000 (142.5) | 0/1,285 |
| 15% | 214 | 164/1,000 | 65/1,000 (214.7) | 0/1,214 |
| 20% | 285 | 0/1,000 | 0/1,000 (284.6) | 0/1,143 |
| 25% | 357 | 0/1,000 | 0/1,000 (357.0) | 0/1,071 |
| 30% | 428 | 0/1,000 | 0/1,000 (428.7) | 0/1,000 |
| 40% | 571 | 0/1,000 | 0/1,000 (570.9) | 0/857 |

At 5% consecutive loss, the larger uncompressed file survived only 18
of 1,357 windows and the smaller survived 1,143. Just three windows
preserved both. The two transfers differ in several ways, including
block size and parity. A separate [ordering check](../reports/2026-12-27-transport-interleaving.md)
holds the 32 KiB transfer's missing positions fixed.

## What interleaving changed on the 32 KiB transfer

The original order spread adjacent bytes across 20 codewords at a time.
With that order, **every** run of 1,100 consecutive missing replies still
allowed both files to be recovered. At 1,101 replies the start position
mattered. No start worked beyond 1,232 missing replies.

I kept the same files, stream positions, rejected reply and original gaps
and re-encoded the byte values at each depth that preserves the original
length. Only the depth-20 row came from the live model. The other rows
simulate the codec on fixed gaps. They say nothing about how a model would
handle different byte values during generation.

| Interleave depth | Longest gap safe everywhere | Longest gap safe somewhere | Successful starts at 5% | At 10% | At 15% | At 20% | At 25% |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 90 (1.95%) | 282 | 265 | 0 | 0 | 0 | 0 |
| 4 | 194 (4.21%) | 521 | 3,487 | 178 | 0 | 0 | 0 |
| 5 | 236 (5.12%) | 667 | 4,382 | 455 | 0 | 0 | 0 |
| 10 | 513 (11.12%) | 1,163 | 4,382 | 4,152 | 472 | 242 | 11 |
| 20 | 1,100 (23.85%) | 1,232 | 4,382 | 4,152 | 3,921 | 3,691 | 2,761 |
| Possible starts | | | 4,382 | 4,152 | 3,921 | 3,691 | 3,460 |

No window at 30% or 40% succeeded at any depth. The check covered
4,612 start positions per ordering. At each start, the assembler verified
the largest successful interval and the first failing interval if one
fit before the end. All 43,774 boundary checks agreed with the block
counts. The seven depth-20 fractions also matched the earlier exhaustive
replay. A separate calculation using sorted positions within each codeword
reproduced the thresholds and success counts.

## Exact check on uniform reply losses

After the simulation, I calculated the fraction of all possible
fixed-size loss patterns that preserve both 32 KiB files. This calculation
is conditional on the archived 4,612 replies. It addresses sampling
variation among masks. It cannot predict how often new files will arrive.

Each valid position supplies one distinct, correct byte. I checked every
byte and address against the original encoding. The 40 blocks need 81
known bytes apiece. A block with `b` good bytes can lose at most `b - 81`
more. For exactly `j` removals there are `comb(b, j)` choices in that
block. The counts below are sufficient to reproduce the calculation
without the underlying messages. The one rejected reply can be removed
or kept without changing any block's known bytes.

| Additional loss | Random successes | Fraction of all subsets preserving both |
|---:|---:|---:|
| 5% | 1,000/1,000 | 1 minus about 1.04 × 10⁻¹⁴ |
| 10% | 1,000/1,000 | 99.99994% |
| 15% | 998/1,000 | 99.6833% |
| 20% | 719/1,000 | 69.3801% |
| 25% | 0/1,000 | 0.0835% |
| 30% | 0/1,000 | 0% |
| 40% | 0/1,000 | 0% |

At 25%, seeing no successes in 1,000 draws was consistent with a small
nonzero chance. At 30%, losing 1,384 replies leaves only 3,228 replies
for 3,240 required bytes. Recovery is impossible at that loss level.
The largest uniform removal count retaining at least 95% of possible
subsets was 811 of 4,612 (17.58%). At 812 removals the fraction dropped
to 94.96%.

```python
from fractions import Fraction
from math import comb

# Observed good bytes per block and how many blocks had that count.
histogram = {
    110: 2, 111: 4, 112: 2, 113: 5, 114: 4, 115: 5, 116: 4,
    117: 4, 118: 5, 119: 2, 120: 1, 123: 1, 124: 1,
}
ways = [1, 1]  # One rejected reply, kept or removed.
for b, multiplicity in histogram.items():
    for _ in range(multiplicity):
        result = [0] * (len(ways) + b - 81)
        for j in range(b - 81 + 1):
            choices = comb(b, j)
            for i, count in enumerate(ways):
                result[i + j] += count * choices
        ways = result


def success(removed):
    return Fraction(ways[removed], comb(4612, removed)) if removed < len(ways) else Fraction(0)


for percent in (5, 10, 15, 20, 25, 30, 40):
    removed = round(4612 * percent / 100)
    print(percent, removed, float(success(removed)))
```

This count uses uniform individual reply loss. It does not apply to
whole-post deletions, burst windows, or the unequal pair with a known
substitution.
