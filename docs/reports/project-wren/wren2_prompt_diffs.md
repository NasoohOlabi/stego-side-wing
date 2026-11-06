# WREN-2 prompt diffs (G0–G3)

Production `stego_encode` in `config/workflow_llm_prompts.json` is unchanged. Experimental arms live under `wren_encode`.

| Arm | Writing | Payload | System | User |
| --- | --- | --- | --- | --- |
| G0 | Natural SAE / reflective | No | `_WREN_G0_SYSTEM`: keeps grounded/reflective and subject-action-emotion; says there is no hidden target angle | Thread only |
| G1 | Natural SAE / reflective | Yes | Byte-identical to current production `stego_encode.system_template` | Production user (target angle + research) |
| G2 | Minimal local act | No | `_WREN_G2_SYSTEM`: one conversational act; forbids reflective thesis / SAE recipe; no angle | Thread only |
| G3 | Minimal local act | Yes | `_WREN_G3_SYSTEM`: same minimal act + angle as hidden routing hint | Production user (target angle + research) |

Removed from G2/G3 relative to production: "grounded, and reflective", mandatory subject/action/emotion, and the distant-angle-to-generic-cue writing recipe (G3 still allows one ordinary cue for recoverability).

G4/G5 (three frozen held-out human replies) and BARB were generated as code-level styles, **not** written into live `workflow_llm_prompts.json`. Production `stego_encode` remains unchanged. Screen: `g4_g5_barb/g4_g5_barb_screen48_20260919`.

Renderer: `services.wren_pilot.render_arm_prompts`. Style ids: `wren_g0`, `natural`, `wren_g2`, `wren_g3`.
