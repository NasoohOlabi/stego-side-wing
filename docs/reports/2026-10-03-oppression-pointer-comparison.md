# OPPRESSION pointer comparison

This note records the implementation before the pointer change. See
[the implementation and batch report](2026-10-03-oppression-implementation-and-batch.md)
for the subsequent exact-text trie codec and validation.

OPPRESSION offers smaller pointer formats in some configurations. Its published evaluation does not establish better exact, lossless compression than this repository's character-span codec. No implementation changes were made for this review.

## Sources and scope

- Local paper: `D:/Master/PapersBank/2024 Look Whats There Utilizing the Internets Existing Data for Censorship Circumvention with OPPRESSION.pdf`.
- [Online paper](https://censorbib.nymity.ch/pdf/Zillien2024a.pdf), especially sections 3.3, 3.4, 5.1, 5.3.5, and 5.3.7. Relevant local PDF pages 5, 6, and 12 were rendered and inspected.
- [Author implementation](https://github.com/Stego-Punk-Lab/OPPRESSION/tree/26a68a54ad84a6ae929510cb06a922fb8b5dbe4a), pinned to the inspected revision.
- Local working files, including existing uncommitted changes, inspected on 2026-10-03: [codec](../../src/workflows/utils/stego_codec.py), [dictionary construction](../../src/workflows/utils/text_utils.py), and [sender](../../src/workflows/pipelines/stego.py).

## Pointer formats

The local `compress_payload` function at `stego_codec.py:443` represents a match as `(doc, idx, len)` measured in Python characters. Its emitted dictionary record is:

```text
1 kind bit + b(D) + b(C_doc) + b(C_max)
b(x) = ceil(log2(x + 1)), for positive x
```

`D` is dictionary entry count, `C_doc` is the referenced document's character count, and `C_max` is the largest dictionary document's character count. There is also one method bit for the whole message. Literal runs cost one kind bit, eight length bits, and their original UTF-8 bytes. If dictionary encoding is no shorter, the codec emits raw UTF-8 with a method bit. This path's standard fallback is not gzip or zlib. The codec uses dynamic programming to choose between literal runs and the maximum match found at each source occurrence; this should not be described as globally optimal over every possible match length.

OPPRESSION's first approach uses the same tuple structure, measured in words. Table 2, PDF page 5 / printed page 84, includes:

| Configuration | Document bits | Word-offset bits | Length bits | Total |
| --- | ---: | ---: | ---: | ---: |
| Standard | 5 | 15 | 4 | 24 bits |
| Books | 3 | 17 | 4 | 24 bits |
| General | 18 | 18 | 4 | 40 bits |

These are particular corpus bounds, not a universal three-byte result. Word offsets need fewer bits than character offsets for the same text, and a bounded word-sequence length needs fewer bits than the local longest-document-based length field. A word sequence may also require multiple pointers where the local codec uses one exact character span.

OPPRESSION's second approach sends a trie node ID identifying a complete word sequence. Section 3.4.3, PDF page 6 / printed page 85, describes two-byte IDs for up to 65,535 IDs and three-byte IDs for up to 16,777,215 IDs. It removes explicit document, offset, and length fields but requires both endpoints to construct identical tries. IDs can grow as the trie grows. Section 5.1 reports most matched chunks were one or two words, and greater tree depth did not always improve compression.

## Exactness prevents a direct benchmark conclusion

The [author sanitizer](https://github.com/Stego-Punk-Lab/OPPRESSION/blob/26a68a54ad84a6ae929510cb06a922fb8b5dbe4a/Doc_Pointer/sanitizer.py) lowercases input, removes all digits and substantial punctuation, and normalizes spaces. The [tree evaluation](https://github.com/Stego-Punk-Lab/OPPRESSION/blob/26a68a54ad84a6ae929510cb06a922fb8b5dbe4a/Tree_Node/node_id_eval.py) uses sanitized source and target files. Paper section 5.3.5 explicitly says storing general text requires adaptations for punctuation and other characters.

There is a further caveat in the published code. The [evaluation shell script](https://github.com/Stego-Punk-Lab/OPPRESSION/blob/26a68a54ad84a6ae929510cb06a922fb8b5dbe4a/Tree_Node/run_all_sim.sh) does not enable `--spell`. The evaluator defaults spelling to false, and [tree compression](https://github.com/Stego-Punk-Lab/OPPRESSION/blob/26a68a54ad84a6ae929510cb06a922fb8b5dbe4a/Tree_Node/node_id_tree.py) then emits a null node for absent words, which decoding skips. The paper explicitly allows this option. Published ratios therefore must not be treated as proof of exact recovery of arbitrary original messages.

Both approaches rely on shared external text. Setup, storage, synchronization, and dictionary identification must be accounted for consistently. Section 5.3.7 mentions a roughly 1 GB trie at both endpoints in their scenario. OPPRESSION supplies compression for an existing transport; it does not replace this project's linguistic selection channel.

## Small local verification

Called the current codec directly using a synthetic dictionary of 32 documents, maximum length 1,023 characters. Document 7 contained `meet me at the station at noon` at character offset 900. This is an illustrative codec check, not a comparative corpus benchmark.

| Payload | Raw UTF-8 | Encoded stream | Exact roundtrip |
| --- | ---: | ---: | --- |
| `meet me at the station at noon` | 240 bits | 28 bits | Yes |
| `e at the sta` | 96 bits | 28 bits | Yes |
| `Meet me at the station at noon!` | 248 bits | 62 bits | Yes |

The record cost was `1 + 6 + 10 + 10 = 27` bits, plus one message method bit. These counts exclude transport framing and encryption. The case/punctuation example demonstrates preservation costs; the fragment example demonstrates that character references can represent partial words.

## Useful changes to consider

1. Encode document IDs against `D - 1` and character offsets against `C_doc - 1`. The current count-as-inclusive-maximum wastes one bit at power-of-two counts, e.g. six rather than five bits for 32 document IDs. Sender and receiver must change together.
2. Compare bounded or variable-length match-length fields with the current `b(C_max)` field, retaining a way to encode long spans. The best choice depends on actual length distributions.
3. Evaluate deterministic exact-string phrase IDs with literal fallback. This borrows the tree-ID idea while preserving case, punctuation, whitespace, digits, and Unicode.
4. Compare the same messages and corpus, require exact UTF-8 recovery, and include literals, headers, versioning, dictionary setup, and framing. Per-pointer size alone is insufficient.

The current multi-frame preparation at `stego.py:317` calls `protect_payload` first, then `_compress_payload(protected_payload, [])`. It supplies an empty dictionary, so changing the pointer codec alone will not reduce that path's payload size. The single-post sender likewise calls `protect_payload` before dictionary compression. In `secure_compact_v2`, zlib compression happens inside protection, followed by encryption and textual wrapping; `hmac_xor_v1` encrypts the original UTF-8 bytes without that zlib step. External text references would generally need to be applied before protection to exploit plaintext phrase matches. That requires an explicit shared codec/protocol design rather than just changing pointer widths.
