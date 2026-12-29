# Which consecutive gaps can the archived 32 KiB pair tolerate?

This is a post hoc, codec-only check. The first loss replay found that
consecutive loss at 20% left both files intact in all 3,691 windows on
the 32 KiB pair. The smaller unequal transfer failed in all but three
windows even at 5%. Compression, block size, parity, interleaving and file
sizes differed between those transfers. This check isolates the byte
ordering in the larger transfer while holding the recorded gaps fixed.

Use the archived 4,612 emitted positions in their recorded order. Verify
that each accepted observation has the original stream, address and value.
Require unique valid positions and no substituted bytes. Preserve the 508
unfilled slots and the one observed rejection. Each codeword has 81 data
and 47 parity bytes. Re-encode the two original files at every interleave
depth giving 20 full blocks per stream. Those depths are 2, 4, 5, 10 and 20.
Depth one would use only 19 blocks in the first stream.

At each depth, replace only the byte value of each usable position with the
one produced by that ordering. For every start position, find the longest
non-wrapping gap that still leaves 81 known bytes in every block. Check
the last passing length and, when there is room, the next length through
the actual assembler. Check all seven fractions in the archived replay
against the depth-20 result. Record the longest gap tolerated at every
possible start and the longest gap tolerated at any start.

This tests a fixed delivery pattern. The other depths would require
different messages in the replies, which might change the sender's success
and the receiver's mistakes. Only depth 20 was sent through the model.
The overlapping windows are a sensitivity analysis of one transfer.
