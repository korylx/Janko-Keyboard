# Agent guide: `keyboard/` MIDI controller

Context for AI agents working on this tree. **User-facing** setup and key maps live in [../README.md](../README.md)—link there instead of duplicating tables.

## Local plans

Active plans belong in [`../context/active/`](../context/active/) with tool-neutral filenames; a plan is active while it is in that folder. Completed or archived plans belong in [`../context/plans/`](../context/plans/), where historical authoring-tool subfolders may remain. If a tool writes a plan elsewhere, move the canonical file into the appropriate folder before finishing. The workspace rule is [`../AGENTS.md`](../AGENTS.md); the folder layout is [`../context/README.md`](../context/README.md).

## What this is

- **Windows-only** Python app: low-level keyboard/mouse hooks + optional hall-effect analog → **Linear QWERTY MIDI** (Windows MIDI Services loopback). Requires 64-bit Windows 11 25H2 or later. No loopMIDI or separate loopback install.
- **Not runnable in WSL** for real behavior (`main.py` exits on non-`win32`). Unit tests for pure logic run on Linux/macOS.
- **Run (GUI):** `run.bat` or `py -3 main.py` from this folder. First compile `native\lq_midi\build.bat` so `lq_midi.dll` exists. After that, Python/hook edits only need an app restart. **Dev console:** `py -3 main.py --console`. Config: `config.json` beside `main.py` / the built `.exe` (shipped layout: `extended_janko`). Default MIDI port: `Linear QWERTY MIDI`.
- **Native DLL (Windows, once per machine / after C++ edits):** `native\lq_midi\build.bat`. Needs MSVC Build Tools or Visual Studio with the C++ workload, plus a Windows 11 SDK (`cl.exe`, `cppwinrt.exe`). First run downloads `Windows.Devices.Midi2` from GitHub into `native/lq_midi/packages/`. VS Code is only the editor; it does not provide `cl.exe`.
- **Frozen exe (Windows):** `packaging\build.bat` builds the native DLL, runs `test_packaging_imports`, PyInstaller, `verify_dist` → `dist\LinearQwertyMidi\`. Module list: `packaging/pyinstaller_hiddenimports.py`. Windowed crashes → `LinearQwertyMidi-crash.log` beside the exe.
- **Installer (release only):** `packaging\installer.iss` is a separate Inno Setup step after `packaging\build.bat`. It packages `dist\LinearQwertyMidi\` into `LinearQwertyMidi-setup.exe`. It does not run PyInstaller.

## Entry points

| File                                               | Role                                                                                     |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `main.py`                                          | Argparse; GUI default; starts `MidiRuntime` + `AppWindow` or `--console`                 |
| `app_runtime.py`                                   | Win32 message loop (~1 ms hall poll), hooks, raw input, cooperative `request_shutdown()` |
| `status_sink.py`                                   | Thread-safe status buffer (console / future UI; unused in default GUI)                   |
| `hook.py`                                          | `KeyboardController`: construct, Win32 hook install/restore, public setters, `ingest_key`, `poll_hall`, `advance_ms`, `overlay_snapshot` |
| `hook_input.py` / `hook_remap.py`                  | Key ingest, arm chord, modifiers; remap actions                                          |
| `hook_notes.py` / `hook_hall.py`                   | Shared note start/stop and sustain; Hall poll and raw note-on                            |
| `hook_expression.py` / `hook_overlay.py`           | Slide, glide, strum, aftertouch; overlay highlight snapshot                              |
| `hook_clock.py`                                    | Shared monotonic/perf clock. Tests advance it with `advance_ms`                          |
| `keymap.py`                                        | `extended_janko` / `janko` + `true_janko`; `parse_arm_chord_vk()`                        |
| `config.json`                                      | Port, layout, hall_effect, velocity, `arm_chord_vk` (default `"a"`)                      |
| `raw_mouse.py`                                     | Hidden window + Raw Input (mouse + keyboard), `on_key` → hook                            |
| `attackshark_analog.py`                            | Hall polling / travel (when `hall_effect.enabled`)                                       |
| `midi_out.py`                                      | Default output via `lq_midi.dll` loopback; optional WinMM hardware ports                 |
| `native/lq_midi/`                                  | MSVC C++/WinRT DLL that creates/reuses the `Linear QWERTY MIDI` Windows loopback         |
| `setup_wizard.py`                                  | First-launch / Setup… guide; blocks launch until Windows MIDI Services can publish the port |
| `midi_smoke.py`                                    | Windows-only open/send/close check for the loopback sender                               |
| `packaging/build.bat` / `installer.iss`            | Frozen exe folder, then optional setup exe                                               |
| `overlay_ui.py` (`AppWindow`) / `overlay_model.py` | Main map window (Scroll Lock toggles visibility)                                         |
| `overlay_settings.py` (`SettingsWindow`) / `overlay_remap.py` | **Settings…** Toplevel: Settings tab (MIDI, window, expression, layout, strike tuning) + Remap Keys tab (`key_remaps`) |
| `strike_estimators.py` / `strike_calibration.py`   | Note-on speed: motion-mean only; optional piecewise cal (`knots`) from sweep or soft/hard |
| `config_io.py`                                     | `save_config()` — GUI writes selective keys back to `config.json`                        |

**UI split:** Main row = scale, tonic, transpose, RGB, **Settings…**, **Remap Keys…** (opens `SettingsWindow` on the Remap Keys tab). Rare/setup lives in `SettingsWindow`; do not cram calibration histogram or per-key CC/bend controls back onto the map strip.

**Config persistence:** `KeyboardController.bind_config_storage()` + `_persist_config()`. Settings, `key_remaps`, and main-map scale/RGB/octaves save to `config.json`. Strike cal always persisted under `hall_effect.strike.calibration`. **MIDI `port`** is saved but needs **app restart**; channel/dual_channel update `MidiOut` at runtime. Dual channel and MPE cannot both be active. Empty or legacy `loopMIDI Port` values migrate to `Linear QWERTY MIDI`. The Windows loopback stays after the app closes. If save succeeds, it also returns after reboot.

**Hall strike (current design):** `stroke_max_ms` motion-anchored mean speed → MIDI; depth/accel/modes removed as noise. Cal **replaces** default curve when enabled. Shipped `config.json` may include factory `knots`.

`vendor/HallJoy/` is a **reference** vendor tree—do not treat as part of this app unless the task is explicitly about hall/analog integration.

## Control flow (armed)

1. **`WH_KEYBOARD_LL`** → `KeyboardController._low_level` → `_ingest_key` → `_handle_key` (swallow = return `1` from hook). Tests enter the same path through `ingest_key`.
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
8. **Do not reintroduce loopMIDI** or a separate loopback install. Default output is the in-box Windows loopback named `Linear QWERTY MIDI`. Empty or legacy `loopMIDI Port` configs migrate through `canonical_port_name()`.
9. **Loopback lifetime** belongs to Windows MIDI Services, not the app process. `lq_midi_probe` / `lq_midi_open` reuse or create it. `lq_midi_close` disconnects the sender and leaves the loopback in place. Prefer the basic MIDI 1.0 loopback when that transport is available; otherwise use the in-box MIDI 2.0 pair, with Ableton listening on `Linear QWERTY MIDI` and the app sending to `Linear QWERTY Out`. Keep unique ids `linearqwertymidi`, `linearqwertymidia`, and `linearqwertymidib`. Try to save the loopback; if save is denied, keep the running port and do not fail send.
10. **C++/WinRT:** `lq_midi.cpp` must include the generated loopback and ServiceConfig headers, plus `<winrt/Windows.Foundation.Collections.h>`.
11. **Python/hook edits do not need PyInstaller.** Rebuild `lq_midi.dll` only after changing `native/lq_midi/`.
12. **Dual channel and MPE are mutually exclusive.** Dual channel sends top-hand notes on the low-rows channel and bottom-hand notes on the high-rows channel, including extended_janko Caps/Shift/Enter on the bottom hand. MPE allocates a member channel per note and wins if a config has both flags set. Enabling one mode turns the other off.
13. **Sustain row targets live on keymap Sustain remaps** (`both` / `low` / `high`). Unmapped Space sustains both Dual channel rows. There is no Settings checkbox for Space sustain rows. In Dual channel, a released note stays held while sustain is active for that note's row channel, and the matching CC 64 is sent on each targeted row channel.
14. **Hook timing reads `hook_clock`**, not `time.monotonic()` / `time.perf_counter()`. Key-down and Hall note-on share `_begin_sounding_note`. Turning latching Silent Fret off clears auto-fret grace immediately; grace after Strum release remains.
15. **First launch calls `set_key_remaps`**, which applies the Hall or non-Hall default preset. Do not drop that method.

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

New controller playback checks use the front door in `controller_harness.PlaySession`: `press` / `release`, `hall_raw` then `poll_hall`, controller setters, `advance`, ordered MIDI `events`, and `snapshot().down_vks`. `test_press_checks.py` starts from a real key or Hall press; keep those assertions stable when internals move. `test_play_scenarios.py` covers default remaps, MIDI modes, Dual-channel sustain, live setting changes, Hall fallback, and layout. Older tests may still call `_ingest_key`; if a private move breaks one, retarget it to the front door. Do not loosen a press check to match new internals.

Unit tests cover port-name migration (`test_midi_out.py`) and do not open the loopback. A Linux pass does not run the real Windows hook, Hall HID, Qt windows, loopback lifetime, or Ableton. Hook integration, MIDI port lifetime, and Caps behavior require **manual test on Windows**:

1. `native\lq_midi\build.bat`, then `py -3 midi_smoke.py` — probe/open/send/close the loopback sender. The port stays after close.
2. `run.bat` or `py -3 main.py` — one window, map visible if `overlay.enabled`. Device name in DAWs: `Linear QWERTY MIDI`.
3. Arm/disarm (Ctrl+Shift+A); status line under the map updates.
4. Hall board (if enabled): notes follow travel; no stuck notes on disarm.
5. Scroll Lock hides/shows map; **closing the window** quits and releases MIDI/hooks. `Linear QWERTY MIDI` stays in the DAW port list.
6. `py -3 main.py --console` — Ctrl+C quits with cleanup (dev).
7. Ableton: enable **Track**, **Remote**, and **MPE** on `Linear QWERTY MIDI`, then confirm notes, sustain, slide, glide, and per-key aftertouch. Close and reopen the app in the same Ableton session and confirm notes still arrive. After a successful save, start Ableton first, then the app.

Pre-25H2, missing `lq_midi.dll`, missing Windows MIDI Services, missing loopback transport, or Legacy MIDI mode must fail with a clear error. Do not treat a WSL unit-test pass as Windows MIDI verification. `packaging\build.bat` is for the frozen exe, not for day-to-day hook testing.

## Debugging tips

- `main.py` / config: enable hook **`debug`** if present (prints `ll vk=… eat=…` in the GUI log or `--console`).
- Stuck notes: hall raw path—check `_held_notes`, `_hall_note_off_from_hook`.
- Stuck Shift after arm: `_flush_modifiers_to_os` on toggle; Shift is a mapped note when armed.

## When changing behavior

- Update **../README.md** if user-visible keys, arm chord, config keys, MIDI port, or Settings scope change.
- Update **this file** only for architecture/invariants agents must keep straight—not for release notes or bug history.
- New settings controls: add hook setter + snapshot fields on `OverlaySnapshot` + sync in `SettingsWindow.sync_from_snapshot`; prefer persisting via `_persist_config()` unless explicitly session-only.

## Delegating subagent work (CLI)

- You can delegate subagent tasks via terminal using the `agent` CLI (`agent --cwd /workspace/keyboard --always-approve -p "..."`) or `codex` CLI.
- **Prefer `agent` CLI over `codex` (and over built-in subagents when requested) for quota reasons.** Keep prompts focused (single-file or small-scope edits) so headless `agent` runs complete quickly without stalling.
