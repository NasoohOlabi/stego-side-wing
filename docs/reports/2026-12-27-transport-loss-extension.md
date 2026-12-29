# Additional conversation loss on the two December 26 follow-ups

Plan fixed on December 27 before applying the masks. This exploratory
extension of the changing-conversations study uses the archived
1,024 + 64 byte pair and the compressible 32 KiB pair. Keep these
separate from the 30 newly assigned batches. Each transfer contributes
one original set of visible replies and receiver decisions.

Check the live receiver output against all its saved observations. Check
the recovered files byte for byte. Join the visible observations to their
original emission order using the existing records. Apply additional loss
to those emitted replies. Do not repair existing sender gaps or reset
classification errors. Preserve the eligible roster, including lost posts.

At 5, 10, 15, 20, 25, 30 and 40 percent loss, draw 1,000 seeded uniform
subsets without replacement within each draw for individual replies and
for entire active posts. Sample posts from those with at least one emitted
reply. Round the removal count to the nearest integer using Python round.
Use fixed seed 27122404 plus the transfer name, loss type and percentage.
For consecutive reply loss, test every possible non-wrapping starting
position in emission order, including both endpoints. These windows
overlap. They are an exhaustive check of that single ordering.

Run the transport assembler on each surviving feed. Count both files
exact, each file exact, unexpected or wrong files released and the actual
number of replies removed. Report these as conditional fractions of
masks, never as new independent transfers or a population delivery rate.
Run entirely on CPU with no new model requests or live platform traffic.
