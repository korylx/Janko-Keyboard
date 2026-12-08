# Live RGB pilot (R85 HE)

Goal: learn whether **physical** per-key on/off can update at interactive rates without `SET_USERPIC` flash.

## Open source map

| Project | Path | Real-time per-key on/off? |
|---------|------|---------------------------|
| [monsgeek-akko-linux](https://github.com/echtzeit-solutions/monsgeek-akko-linux) | `vendor/monsgeek-akko-linux` | **Yes, with patched FW** — `0xE8` `LED_STREAM` (+ sparse page `0xFD`). Cloned here for reference. |
| [sharkfin](https://github.com/dniminenn/sharkfin) | `vendor/sharkfin` | No — batch USERPIC only. |
| [vgn_iot_driver](https://github.com/pandazz77/vgn_iot_driver) | — | Same RongYuan stack; gRPC bridge + docs. |

**Stock R85 HE (your board):**

- `0xE8` **/ sparse** `0xFD`: almost certainly **unsupported** until you flash monsgeek-style patch (see their `docs/FIRMWARE_PATCH.md`).
- `0x0D` ****`SET_AUDIO_VIZ` **+ mode 20/22**: host stream ~20–50 Hz, **column/spectrum bars**, not arbitrary per-key masks (music-follow *feel*, not chord-tone map).
- **Mode 8 key shadow**: realtime **on physical press** only; firmware picks colors; no host bitmask.
- `SET_USERPIC`: on/off is possible but **not realtime** (flash + cooldown) — not this pilot.

Music-follow “keys on, firmware colors” on stock FW is likely a **host-fed mask opcode** still to be captured from Attack Shark’s IOT driver; it is **not** in sharkfin or this repo yet.

## Run (Windows, USB)

From `keyboard/`:

```text
py -3 pilot/rgb_live_probe.py patch
py -3 pilot/rgb_live_probe.py mode8
py -3 pilot/rgb_live_probe.py audio --seconds 8
py -3 pilot/rgb_live_probe.py stream-sparse --seconds 10
py -3 pilot/rgb_live_probe.py stream-blink --seconds 10
```

Close other apps that open the vendor HID interface.

### How to read results

1. `patch`: prints `No 0xCAFE` → stock; no patched `0xE8` path.
2. `stream-sparse` **/** `stream-blink`: if LEDs blink fast → you have (or gained) patch streaming; **that** is the path for chord-tone on/off later (sparse white/black by matrix index).
3. `audio`: moving rainbow bars → host streaming works, but wrong semantics for chord map.
4. `mode8`: press keys → reactive light; confirms firmware-only path, not MIDI-driven map.

## Tests (Linux / CI)

```bash
cd keyboard && python3 -m unittest pilot.test_rgb_live_packets -q
```