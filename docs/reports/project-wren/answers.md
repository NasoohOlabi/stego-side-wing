# WREN answers, with evidence

Date: 2026-09-19. Branch: `project-wren-j1-standout`. This file answers every decision and unknown in [project-wren-j1-standout.md](../../plans/project-wren-j1-standout.md). Frozen J1 remains **126/244 vs 69/244**.

Nasouh's `/goal try them all` is the double-confirm for G0–G3 prompt arms in `config/workflow_llm_prompts.json`. Production `stego_encode` text was not replaced; G1 is a frozen copy of it.

## Questions and answers

### 1. Is the 23.4-point J1 gap sampling noise?

**No.** The audit still reproduces 126/244 (51.6%) vs 69/244 (28.3%), McNemar p = 5.46e-8, bootstrap 15.2–31.1 points. Evidence: `docs/reports/project-wren/evidence.json`.

### 2. Should we disable sharpening first?

**No.** Saved traces: 237/244 drafts, 7/244 context-sharpen. Draft detection in the frozen set was already 123/237 (51.9%). Evidence: `docs/reports/project-wren/w4_acceptance_traces.json` (`draft_n` 237, `sharpen_n` 7).

### 3. Does the natural instruction package itself produce the recognizable form (H1)?

**Partly, and J1 now says the recipe alone is not the gap.** Heuristic openers: G0 12.1% vs G1 23.2%. Accepted-carrier J1: G0 **12/48 (25%)** and G2 **12/48 (25%)** vs G1 **12/24 (50%)**. No-payload natural writing is detected at ZLG-like rates; payload-bearing accepted carriers are not. Evidence: `g0g3_screen48_summary.json`, `overnight_screen48_results.json`.

### 4. Does target-angle conditioning add further distortion (H2)?

**Yes for writing, mixed for J1.** Angle pressure still produces off-thread essays in canaries, and G1 has the peak opener rate. On accepted carriers, G3 J1 **15/29 (51.7%)** is statistically the same as G1 **12/24 (50%)**. Recovery: G1 **24/48 (50%)**, G3 **29/48 (60.4%)**. Four leftover gen failures are LM Studio context overflows (`n_keep` 48k–56k vs `n_ctx` 45824). Evidence: `g0_g3_live_20260919`, `j1_screen48_20260919`, `overnight_screen48_results.json`.

### 5. If G3 improves J1 but loses recovery, what then?

**Do not select G3.** Recovery is better than G1 (60.4% vs 50.0%), so the “lose recovery → W3” branch does not fire. Accepted-carrier J1 does **not** improve (51.7% vs 50.0%). Keep gates; no confirmatory lock. Evidence: `overnight_screen48_results.json`.

### 6. Should G4/G5 and BARB run in this screen?

**They were run on screen_48 after G0–G3 scoring.** G4 (no payload, frozen human style examples) J1 **2/44 (4.5%)**. G5 recovery **28/48 (58.3%)**, accepted J1 **10/28 (35.7%)**. BARB recovery **15/48 (31.3%)**, accepted J1 **11/15 (73.3%)**. G5 is the only payload arm with a J1 drop vs G1 without a recovery collapse; BARB remains loud on accepted carriers. Empty-insert BARB headlines stay invalid. Evidence: `g4_g5_barb_screen48_20260919/summary.json`, `g4_g5_barb/j1_screen48_20260919`.

### 7. Do broad conclusions / emotional openings cause detection beyond opener token and length (H3 / W2)?

**Structural rewrite helps a little; opener-only does not; length-only hurts.** DecodePipeline exact: original 40/48, opener 11/12, structural 43/47, length 40/48. J1: original **20/48 (41.7%)**, opener **5/12 (41.7%)**, structural **16/47 (34.0%)**, length-only **37/48 (77.1%)**. Edits keep recoverability. They are post-hoc, not sender reproductions. Two independent annotators on ≥60 texts were still not completed. Evidence: W2 decode JSON in terminal `888729`, `w2_screen48_20260919/j1`.

### 8. Are parent–angle pairs poor fits for the actual parent (H4 / W3)?

**Yes for fit, no as the main J1-hit explanation.** Blind a1 labels on 80 stratified pairs:

| Label | Overall | J1 detected (40) | J1 missed (40) |
| --- | --- | --- | --- |
| Post relevant | 65/80, 81.3% | — | — |
| Parent relevant | 30/80, 37.5% | 19/40, 47.5% | 11/40, 27.5% |
| Ordinary-reply expressible | 20/80, 25.0% | 13/40, 32.5% | 7/40, 17.5% |

Mismatch is common (only a quarter of pairs look like one ordinary reply). Detected rows were *more* parent-relevant than misses, so parent mismatch does not explain why ours is caught more often. That matches the plan's Columbia counterexample (`1lqc72m`: mismatch + J1 miss). Evidence: `parent_fit_audit/summary.json`. Second annotator was not available.

23/80 selected parents had **empty bodies** in the snapshot; recovery used the last nonempty ancestor. That is a codebook/parent-selection defect, not a labeling artifact.

Parent-quota **generation** on screen_48 does not close the J1 gap and mostly destroys recovery: K=8 and K=16 exact **0/48** (J1 21/37 and 24/37 on emitted); K=32 exact **2/48** (J1 16/27). Conversational four-frame K=8: 23 exact / 39 emitted, J1 41/142 carriers, 26/42 bundles with any detection. Eligibility is not the bottleneck (48/48 posts at K=8 and 16; 41/48 at K=32; ~9.9/9.6/7.7 mean bits). Evidence: `parent_quota_screen48`, `parent_codebook_k{8,16,32}_20260919`, `conversational_k8_20260919`.

### 9. What recoverable bits should a parent-quota codebook count?

**`floor(log2(C)) + floor(log2(K))` at K ∈ {8,16,32}.** Underfull parents are ineligible and stay in coverage accounting. A later pair-enumeration codec is `floor(log2(M))` and must not be silently mixed in. Tests: `src/tests/test_wren_parent_fit.py`. Sender/receiver hashes match in `shared_parent_codebook_hash`.

### 10. Does acceptance filtering or candidate order amplify the style (H5 / W4)?

**Order can matter; sharpening cannot be the main cause; first drafts are quieter than accepted carriers.** Historical: 237/244 drafts, 7/244 sharpen; mixed `candidate_index`. Live first-draft J1 (text differs from accepted): G1 **12/33 (36%)**, G3 **14/35 (40%)**, G5 **7/33 (21%)**, BARB **13/32 (41%)** — all below the matching accepted-carrier rates. First-draft exact decode: G1 21/48, G3 23/48, G5 18/48, BARB 13/48. Randomized sharpen on screen_48 assigned 19 posts, accepted 13 exact, and only **1** sharpen-accepted; sharpen J1 8/16 (50%). Evidence: `w4_acceptance_traces.json`, `first_draft_j1_canary4_20260919`, `sharpen_screen48_20260919`.

### 11. Does the J1 result survive slate / protocol / judge changes (W5)?

**Yes, the gap survives protocol and judge changes on screen_48; it does not replace frozen 244-post J1.** Four-slate Codex: our **91/192 (47.4%)** vs ZLG **63/192 (32.8%)**. Parent-aware: **31/48 vs 23/48**. Unconstrained: **21/48 vs 13/48**. Claude second judge: **37/48 vs 12/48** (gap widens). Extra-human HVG at human p95: human 4/48, extra-human 3/48, our 8/48, ZLG 14/48 — HVG does not reproduce the J1 ranking. Original J1 remains primary. Evidence: `overnight_screen48_results.json`, `w5_screen48_20260919`, `hvg_held_extra_20260919`.

### 12. What is the confirmatory design, and can we run 400 posts now (W6)?

**Not yet.** Screen_48 did not produce a locked treatment: G3 ties G1 on J1; parent-quota generation kills recovery; G5 is the only payload arm with a J1 drop (35.7% accepted) and 58% recovery, but that is still a 48-post development cell, not a confirmatory lock. Discordance 111/244 = 45.5% → n ≈ 358 for 80% power at 10 points; 400 remains the planned new set. Evidence: `wren_split.json`, `overnight_screen48_results.json`.

### 13. Dashboard / prior-analysis overclaims?

Keep the historical numbers. High judge confidence is not calibration. A human receiving the vote does not prove our insert was suspicious. Human reply markers do not refute a parent-context effect. Length evidence is the measured ranks, not the 15-character minimum. The hedge-then-thesis claim stays qualitative.

### 14. Prompt red line / LUCID freeze?

Prompt arms were added under explicit `/goal` confirmation. Fresh G0–G3 generation uses frozen historical parents/angles from the J1 source outputs, not the contaminated August LUCID admission set.

## Workstream status

| Stream | Tried | Proven | Leftover |
| --- | --- | --- | --- |
| W0/WREN-1 | Yes | Content-addressed IDs, slate checks, empty-carrier stealth, J4 key refusal | — |
| W1 G0–G3 prompts | Yes | G1 24/48 recover, 12/24 J1; G3 29/48 recover, 15/29 J1; G0/G2 J1 12/48 | 4 context-overflow gens; no confirmatory lock |
| W2 | Yes | Decode kept; structural J1 16/47 vs original 20/48 | No dual annotators on ≥60 texts |
| W3 parent-fit | Yes | 80 labeled; K=8/16/32 gen+J1; conversational frames | Second annotator; recovery ~0 on parent-quota LUCID |
| W4 | Yes | First-draft J1 quieter; sharpen almost unused | Full rejected-pool ablation |
| W5 | Yes | 384-task 4-slate + parent-aware + unconstrained + Claude + HVG | Does not replace frozen 244 J1 |
| W6 | Yes | Split + power + gates | No treatment; no 400-post set |
| G4/G5/BARB | Yes | G4 J1 2/44; G5 28/48 recover + 10/28 J1; BARB 15/48 + 11/15 J1 | Empty-insert BARB still invalid |

## Commands

```powershell
uv run python docs/reports/project-wren/audit_j1.py
uv run python scripts/run_wren_offline_workstreams.py
uv run python scripts/extract_wren_parent_fit_audit.py
uv run python scripts/write_wren_parent_fit_labels.py
uv run python scripts/join_wren_parent_fit_labels.py
uv run python scripts/run_wren_w5_slates.py
uv run python scripts/run_wren_g0g3_pilot.py --limit 48 --out-dir metrics/experiments/wren/g0g3_pilot_48
uv run python scripts/summarize_wren_g0g3.py
```
