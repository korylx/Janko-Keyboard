# Chord-reactive scale lights — feasibility

This doc is for experiments: lighting that follows **what you play** (chords, held notes) vs the static scale map in [`scale_rgb.md`](scale_rgb.md).

## What the R85 HE supports today

| Mechanism | Typical timing | Role |
|-----------|----------------|------|
| **USERPIC + mode 13** | ~7×100 ms pages + 2 s settle; **~2.5–3 s** per full map | Custom per-key RGB (what we use) |
| **Flash cooldown** | Default **10 s** between batch **starts** | USB safety ([`scale_light_worker.py`](../scale_light_worker.py)) |
| **GET_USERPIC** | — | Write-only from host; not useful for diffing |

Each full pattern is a **flash write**, not a frame buffer. Sharkfin documents endpoint stalls if batches are too frequent ([`vendor/sharkfin/docs/PROTOCOL.md`](../vendor/sharkfin/docs/PROTOCOL.md)).

**Practical full-map rate:** about **0.1–0.2 updates per second** if you respect cooldown — not “several per second.”

## Overlay vs hardware

| Input | Overlay map | Physical RGB |
|-------|-------------|--------------|
| Scale / tonic / global transpose | Immediate | After debounce + upload |
| Per-keyboard octave (arrow up/down) | Immediate | **Unchanged** (by design) |
| Hold octaves (Ctrl, arrows, F-rows) | Shown in note labels | **Unchanged** |

Hardware coloring uses layout + `root_note` + **global transpose** + `bottom_rows_semitones` only (`build_scale_rgb_blob`).

## Experiment ladder (recommended order)

### 1. Overlay-only chord highlight (unlimited rate)

- On each note-on/off, read held pitch classes from the hook (`_held_notes` path in [`hook.py`](../hook.py)).
- Recompute overlay fills only (no `request_scale_light_refresh`).
- Validates UX for “lights follow harmony” with zero HID risk.

### 2. Throttled USERPIC on chord **change**

- Detect chord or pitch-class set **change** (not every note event).
- Debounce ≥3 s; accept 10 s cooldown between hardware batches.
- Palette ideas: shift tonic to chord root, or highlight chord tones in one color vs others.

### 3. Partial per-key updates (research)

- Sharkfin lists `SET_KEY_ONE` for keymap, not for arbitrary RGB without USERPIC.
- Needs a short Windows probe on gen2 opcodes before betting on multi-Hz single-key color.

### 4. Firmware LED modes (not per-key scale)

- Built-in rainbow/ripple modes react in firmware but do not show your scale/chord mapping.

## Hook points for chord logic (future code)

- Note-on/off already maintain held notes and MIDI pitch.
- Chord detection: cluster pitch classes → label (major triad, etc.) or pass-through set.
- Output either `overlay_scale_fills` overrides or a dedicated `overlay_chord_fills(vks, colors)`.

## Bottom line

**Several hardware updates per second with custom per-key colors on this path is not realistic.** Expect at most **one full USERPIC roughly every 10–13 s** if you stay safe. For chord-following **feel**, start with the **overlay** at full keyboard event rate; use HID only when the harmony (or scale root) **changes in a coarse way** you are willing to wait for.