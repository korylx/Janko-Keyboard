# Agent guide: `keyboard/` MIDI controller

Context for AI agents working on this tree. **User-facing** setup and key maps live in [README.md](README.md)—link there instead of duplicating tables.

## What this is

- **Windows-only** Python app: low-level keyboard/mouse hooks + optional hall-effect analog → **Linear QWERTY MIDI** (Windows MIDI Services virtual device). Requires 64-bit Windows 11 25H2 or later. No loopMIDI or other loopback install.
- **Not runnable in WSL** for real behavior (`main.py` exits on non-`win32`). Unit tests for pure logic run on Linux/macOS.
- **Run (GUI):** `run.bat` or `py -3 main.py` from this folder. First build `native\lq_midi\build.bat` so `lq_midi.dll` exists. **Dev console:** `py -3 main.py --console` (status lines in terminal). Config: `config.json` beside `main.py` / the built `.exe` (shipped layout: `extended_janko`). Default MIDI port: `Linear QWERTY MIDI`.
- **Build (Windows):** `packaging\build.bat` builds the native DLL, runs `test_packaging_imports`, PyInstaller, `verify_dist` → `dist\LinearQwertyMidi\`. Module list: `packaging/pyinstaller_hiddenimports.py`. Windowed crashes → `LinearQwertyMidi-crash.log` beside the exe. Native sources: `native/lq_midi/`.

## Entry points

| File                                               | Role                                                                                     |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `main.py`                                          | Argparse; GUI default; starts `MidiRuntime` + `AppWindow` or `--console`                 |
| `app_runtime.py`                                   | Win32 message loop (~1 ms hall poll), hooks, raw input, cooperative `request_shutdown()` |
| `status_sink.py`                                   | Thread-safe status buffer (console / future UI; unused in default GUI)                   |
| `hook.py`                                          | `KeyboardController`: LL hooks, arm/disarm, notes, sustain, modifiers, cleanup           |
| `keymap.py`                                        | `extended_janko` / `janko` + `true_janko`; `parse_arm_chord_vk()`                        |
| `config.json`                                      | Port, layout, hall_effect, velocity, `arm_chord_vk` (default `"a"`)                      |
| `raw_mouse.py`                                     | Hidden window + Raw Input (mouse + keyboard), `on_key` → hook                            |
| `attackshark_analog.py`                            | Hall polling / travel (when `hall_effect.enabled`)                                       |
| `midi_out.py`                                      | Default output via `lq_midi.dll` virtual device; optional WinMM hardware ports           |
| `native/lq_midi/`                                  | MSVC C++/WinRT DLL that hosts the `Linear QWERTY MIDI` Windows MIDI Services device      |
| `overlay_ui.py` (`AppWindow`) / `overlay_model.py` | Main map window (Scroll Lock toggles visibility)                                         |
| `overlay_settings.py` (`SettingsWindow`) / `overlay_remap.py` | **Settings…** Toplevel: Settings tab (MIDI, window, expression, layout, strike tuning) + Remap Keys tab (`key_remaps`) |
| `strike_estimators.py` / `strike_calibration.py`   | Note-on speed: motion-mean only; optional piecewise cal (`knots`) from sweep or soft/hard |
| `config_io.py`                                     | `save_config()` — GUI writes selective keys back to `config.json`                        |

**UI split:** Main row = scale, tonic, transpose, RGB, **Settings…**, **Remap Keys…** (opens `SettingsWindow` on the Remap Keys tab). Rare/setup lives in `SettingsWindow`; do not cram calibration histogram or per-key CC/bend controls back onto the map strip.

**Config persistence:** `KeyboardController.bind_config_storage()` + `_persist_config()`. Settings, `key_remaps`, and main-map scale/RGB/octaves save to `config.json`. Strike cal always persisted under `hall_effect.strike.calibration`. **MIDI `port`** is saved but needs **app restart**; channel/dual_channel update `MidiOut` at runtime. Empty or legacy `loopMIDI Port` values migrate to `Linear QWERTY MIDI`. The virtual device exists only while the app holds it open.

**Hall strike (current design):** `stroke_max_ms` motion-anchored mean speed → MIDI; depth/accel/modes removed as noise. Cal **replaces** default curve when enabled. Shipped `config.json` may include factory `knots`.

`vendor/HallJoy/` is a **reference** vendor tree—do not treat as part of this app unless the task is explicitly about hall/analog integration.

## Control flow (armed)

1. **`WH_KEYBOARD_LL`** → `KeyboardController._low_level` → `_handle_key` (swallow = return `1` from hook).
2. **Arm/disarm:** **Ctrl+Shift+** key from `arm_chord_vk` (default **A**), handled in `_handle_arm_chord_key` before the “disarmed pass-through” gate. **`start_armed`** (default **true**) sets initial `enabled`. **Caps is not the arm key**—it is a normal mapped note when armed.
3. **Disarmed:** most keys pass through (`_handle_key` returns `False`); arm chord still swallowed on the arm VK.
4. **Hall `raw_note_on`:** note **on** from analog/raw path; note **off** from hook key-up (`_hall_note_off_from_hook`) + watchdog. `GetAsyncKeyState` can lie when keys are swallowed—use `_hook_tracks_key_down` / `_key_switch_down_for_midi` where relevant.

## Shutdown / cleanup

- **`uninstall()`** / **`close()`:** unhook, `_silence()`, `_restore_os_keyboard()`, `_clear_modifier_tracking()`. Triggered from `MidiRuntime.shutdown()` on the **runtime thread** (window close, `--console` ctrl handler, or loop exit).
- **`_toggle()` disarm:** `_flush_modifiers_to_os()` (Ctrl/Shift were often left stuck), then same restore path when turning off.
- **Injected** events (`LLKHF_INJECTED`) are never eaten by the hook—they pass through.

## Invariants (do not regress)

1. **Never synthesize `VK_CAPITAL` key-ups** in `_restore_os_keyboard` (loop explicitly skips Caps). While armed, the OS often never saw Caps downs—injected Caps **desyncs Caps Lock** until reboot/sign-out.
2. **Do not add “heal Caps”** via `keybd_event` / SendInput on quit—same failure mode; no reset utility is supported.
3. **While armed**, Caps in `offsets` must be handled via `_handle_key` (arm VK too).
4. **Arm chord** must work **disarmed** (handled before `if not self.enabled: return False` for note keys)—implemented via `_handle_arm_chord_key` early in `_handle_key`.
5. **Modifier key-ups:** generic `VK_SHIFT` / `VK_CONTROL` ups must resolve to left/right via `modifier_event_vks` (see `test_hook_modifiers.py`).
6. **`_os_key_event`** uses **MapVirtualKey** scan codes, not scan `0`.
7. Prefer **minimal diffs**; match existing ctypes/threading style. No new pip deps.

## Known limitations

- **Caps as a MIDI note while armed** swallows Caps from the OS; mild desync possible without third-party tools.
- **External Caps remappers** (AutoHotkey `SetCapsLockState`, `CapsLock &` layers, SharpKeys) conflict with this app—exit them before running or debugging; see README § Caps Lock and global remaps.

## Live / chord-reactive physical RGB (do not pursue)

**Decision:** Host-driven per-key on/off on the R85 HE at note or chord speed is **not a feasible product goal** for this app without custom firmware or undocumented vendor RE. Do not add probes, pilots, or features that assume realtime hardware highlighting (e.g. chord-tone maps across octaves, music-follow-style masks).

**What stock gen2 actually offers:**

| Path | Rate | Fit |
|------|------|-----|
| **USERPIC + mode 13** (`scale_light_worker`, `ry5088_light`) | ~0.1–0.2 full-map updates/s (flash + 10 s cooldown) | Static scale colors only; see [`docs/scale_rgb.md`](docs/scale_rgb.md). |
| **Firmware mode 8 (key shadow)** | Realtime | Physical key press only; not MIDI/chord logic. |
| **Mode 20/22 + host feed** (`SET_AUDIO_VIZ`-class) | ~20–50 Hz | Spectrum/columns; not per-key chord masks. Attack Shark IOT/music-follow uses an undocumented mask path—not implemented in sharkfin (`vendor/sharkfin`). |
| **Patched FW `0xE8` LED_STREAM** | ~30 fps | Proven in third-party projects only with **binary firmware patch**; out of scope for this controller. |

**Overlay map** tints can follow harmony at full rate; that is UI-only and separate from HID RGB. [`docs/scale_light_streaming.md`](docs/scale_light_streaming.md) records the old experiment ladder—treat step 2+ hardware paths as closed unless the user explicitly reopens firmware/vendor work.

**Reference:** sharkfin `vendor/sharkfin/docs/PROTOCOL.md` (USERPIC commits to flash; endpoint stalls if batched too fast).

## Tests (from `keyboard/`)

```bash
python3 -m unittest discover -s . -p "test_*.py" -q
```

Hook integration, MIDI device lifetime, and Caps behavior require **manual test on Windows** (GUI smoke):

1. `native\lq_midi\build.bat`, then `py -3 midi_smoke.py` — probe/open/send/close the virtual device.
2. Launch app (exe or `py -3 main.py`) — one window, map visible if `overlay.enabled`. Device name in DAWs: `Linear QWERTY MIDI`.
3. Arm/disarm (Ctrl+Shift+A); status line under the map updates.
4. Hall board (if enabled): notes follow travel; no stuck notes on disarm.
5. Scroll Lock hides/shows map; **closing the window** quits and releases MIDI/hooks. The DAW port disappears after quit.
6. `py -3 main.py --console` — Ctrl+C quits with cleanup (dev).
7. Ableton: enable **Track**, **Remote**, and **MPE** on `Linear QWERTY MIDI`, then confirm notes, sustain, slide, glide, and per-key aftertouch.

Pre-25H2, missing Windows MIDI Services, or Legacy MIDI mode must fail with a clear error. Do not treat a WSL unit-test pass as Windows MIDI verification.

## Debugging tips

- `main.py` / config: enable hook **`debug`** if present (prints `ll vk=… eat=…` in the GUI log or `--console`).
- Stuck notes: hall raw path—check `_held_notes`, `_hall_note_off_from_hook`.
- Stuck Shift after arm: `_flush_modifiers_to_os` on toggle; Shift is a mapped note when armed.

## When changing behavior

- Update **README.md** if user-visible keys, arm chord, config keys, or Settings scope change.
- Update **this file** only for architecture/invariants agents must keep straight—not for release notes or bug history.
- New settings controls: add hook setter + snapshot fields on `OverlaySnapshot` + sync in `SettingsWindow.sync_from_snapshot`; prefer persisting via `_persist_config()` unless explicitly session-only.

## Delegating subagent work (CLI)

- You can delegate subagent tasks via terminal using the `agent` CLI (`agent --cwd /workspace/keyboard --always-approve -p "..."`) or `codex` CLI.
- **Prefer `agent` CLI over `codex` (and over built-in subagents when requested) for quota reasons.** Keep prompts focused (single-file or small-scope edits) so headless `agent` runs complete quickly without stalling.
