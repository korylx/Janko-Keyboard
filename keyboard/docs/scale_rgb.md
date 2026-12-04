# Scale highlighting on R85 HE RGB

When **hall effect** is enabled and the overlay **RGB** box is checked (or `scale_light.enabled` in `config.json`), the app uploads a per-key pattern to the Attack Shark R85 HE (board **3123**, gen2) and switches backlight **mode 13** (custom pattern).

- **Cyan** — mapped note’s pitch class matches the scale **tonic**.
- **Green** — other in-scale notes (static pitch: layout, `root_note`, global transpose, keyboard octave; not hold modifiers).
- **Red** — mapped note outside the scale.
- **Off** — non-note matrix slots.

Upload runs on a background thread. Hall **poll pauses only briefly around each `SetFeature`** during USERPIC/mode packets; **it keeps running during inter-page gaps and the 2 s flash settle**, so Space/hall CC and travel stay live while colors commit.

## Requirements

- Windows Python (`py -3 main.py`), keyboard on **USB**.
- `hall_effect.enabled: true` in `config.json` so the vendor HID handle is open.
- Close **sharkfin** and **HallJoy** if `SetFeature` fails (exclusive HID).

### Timing (typical, matches sharkfin wire pacing)

| Phase | Default |
|-------|---------|
| UI debounce (`scale_light.debounce_ms`) | 400 ms after last dropdown change |
| 7 USERPIC pages (`flash_page_gap_ms`) | 7 × 100 ms |
| Flash settle (`flash_settle_ms`) | 2000 ms |
| Mode 13 packet | Skipped if already in per-key mode |
| Next full flash (`flash_cooldown_ms`) | Earliest 10 s after a batch **starts** (USB safety) |

**First keys on the board often change during the page loop (~0.7 s after upload starts).** End-to-end is about **2.5–3 s** per batch when mode 13 is already active. The overlay map tints update immediately; only hardware LEDs wait on HID.

Status line shows `debounce …s` or `cooldown …s` while waiting.

## `scale_light` config

| Key | Default | Meaning |
|-----|---------|---------|
| `debounce_ms` | 400 | Coalesce rapid Scale/Tonic changes |
| `flash_cooldown_ms` | 10000 | Minimum time between **starting** two full flashes |
| `flash_page_gap_ms` | 100 | Pause after each USERPIC page |
| `flash_settle_ms` | 2000 | Pause after last page before optional mode packet |
| `timing_log` | false | Log per-phase timings to the app logger |

## Proof / benchmark without the main app

```text
py -3 prove_d_major_rgb.py --time
py -3 benchmark_scale_upload.py
py -3 benchmark_scale_upload.py --read-mode
```

## Overlay controls

**Scale**, **Tonic**, and **Transpose** dropdowns sit above the status line; **RGB** enables hardware upload. Map tints follow live octave and transpose; **physical RGB** uses static layout + global transpose only (arrow up/down octave does not trigger a new flash). See [`scale_light_streaming.md`](scale_light_streaming.md) for chord-reactive experiments.