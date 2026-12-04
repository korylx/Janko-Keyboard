# Agent guide: `keyboard/` MIDI controller

Context for AI agents working on this tree. **User-facing** setup and key maps live in [README.md](README.md)—link there instead of duplicating tables.

## What this is

- **Windows-only** Python app: low-level keyboard/mouse hooks + optional hall-effect analog → **loopMIDI**.
- **Not runnable in WSL** for real behavior (`main.py` exits on non-`win32`). Unit tests for pure logic run on Linux/macOS.
- **Run (GUI):** `run.bat` or `py -3 main.py` from this folder (one Tk window). **Dev console:** `py -3 main.py --console` (status lines in terminal). Config: `config.json` beside `main.py` / the built `.exe` (shipped layout: `extended_janko`).
- **Build (Windows):** `packaging\build.bat` runs `test_packaging_imports`, PyInstaller, `verify_dist` → `dist\LinearQwertyMidi\`. Module list: `packaging/pyinstaller_hiddenimports.py`. Windowed crashes → `LinearQwertyMidi-crash.log` beside the exe.

## Entry points

| File                                               | Role                                                                                     |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `main.py`                                          | Argparse; GUI default; starts `MidiRuntime` + `AppWindow` or `--console` / `--send-test` |
| `app_runtime.py`                                   | Win32 message loop (~1 ms hall poll), hooks, raw input, cooperative `request_shutdown()` |
| `status_sink.py`                                   | Thread-safe status buffer (console / future UI; unused in default GUI)                   |
| `hook.py`                                          | `KeyboardController`: LL hooks, arm/disarm, notes, sustain, modifiers, cleanup           |
| `keymap.py`                                        | Layout name → VK→semitone offsets; `parse_arm_chord_vk()`                                |
| `config.json`                                      | Port, layout, hall_effect, velocity, `arm_chord_vk` (default `"a"`)                      |
| `raw_mouse.py`                                     | Hidden window + Raw Input (mouse + keyboard), `on_key` → hook                            |
| `attackshark_analog.py`                            | Hall polling / travel (when `hall_effect.enabled`)                                       |
| `midi_out.py`                                      | WinMM MIDI out                                                                           |
| `overlay_ui.py` (`AppWindow`) / `overlay_model.py` | Main window: keyboard map and controls (Scroll Lock toggles map visibility)              |

`vendor/HallJoy/` is a **reference** vendor tree—do not treat as part of this app unless the task is explicitly about hall/analog integration.

## Control flow (armed)

1. **`WH_KEYBOARD_LL`** → `KeyboardController._low_level` → `_handle_key` (swallow = return `1` from hook).
2. **Arm/disarm:** **Ctrl+Shift+** key from `arm_chord_vk` (default **A**), handled in `_handle_arm_chord_key` before the “disarmed pass-through” gate. **`start_armed`** (default **true**) sets initial `enabled`. **Caps is not the arm key**—it is a normal mapped note when armed.
3. **Disarmed:** most keys pass through (`_handle_key` returns `False`); arm chord still swallowed on the arm VK.
4. **Dual physical keyboards** (`different_midi_channels_per_keyboard` + ≥2 devices): `_filter` is true. Mapped note keys are often **passed through** the hook so Raw Input still gets `hDevice`, while logic runs in `_handle_key` or hook key-up backup. See `_filter_pass_through_raw_note` and `_low_level`.
5. **Hall `raw_note_on`:** note **on** from analog/raw path; note **off** from hook key-up (`_hall_note_off_from_hook`) + watchdog. `GetAsyncKeyState` can lie when keys are swallowed—use `_hook_tracks_key_down` / `_key_switch_down_for_midi` where relevant.

## Shutdown / cleanup

- **`uninstall()`** / **`close()`:** unhook, `_silence()`, `_restore_os_keyboard()`, `_clear_modifier_tracking()`. Triggered from `MidiRuntime.shutdown()` on the **runtime thread** (window close, `--console` ctrl handler, or loop exit).
- **`_toggle()` disarm:** `_flush_modifiers_to_os()` (Ctrl/Shift were often left stuck), then same restore path when turning off.
- **Injected** events (`LLKHF_INJECTED`) are never eaten by the hook—they pass through.

## Invariants (do not regress)

1. **Never synthesize `VK_CAPITAL` key-ups** in `_restore_os_keyboard` (loop explicitly skips Caps). While armed, the OS often never saw Caps downs—injected Caps **desyncs Caps Lock** until reboot/sign-out.
2. **Do not add “heal Caps”** via `keybd_event` / SendInput on quit—same failure mode; no reset utility is supported.
3. **While armed**, Caps in `offsets` must be handled via `_handle_key` (not blind filter pass-through): `_filter_pass_through_raw_note` includes Caps and the arm VK.
4. **Arm chord** must work **disarmed** (handled before `if not self.enabled: return False` for note keys)—implemented via `_handle_arm_chord_key` early in `_handle_key`.
5. **Modifier key-ups:** generic `VK_SHIFT` / `VK_CONTROL` ups must resolve to left/right via `modifier_event_vks` (see `test_hook_modifiers.py`).
6. **`_os_key_event`** uses **MapVirtualKey** scan codes, not scan `0`.
7. Prefer **minimal diffs**; match existing ctypes/threading style. No new pip deps.

## Known limitations

- **Caps as a MIDI note while armed** swallows Caps from the OS; mild desync possible without third-party tools.
- **External Caps remappers** (AutoHotkey `SetCapsLockState`, `CapsLock &` layers, SharpKeys) conflict with this app—exit them before running or debugging; see README § Caps Lock and global remaps.

## Tests (from `keyboard/`)

```bash
python3 -m unittest test_hook_modifiers test_arm_chord_vk test_arrow_cc test_extended_janko test_status_sink -q
```

Hook integration and Caps behavior require **manual test on Windows** (GUI smoke):

1. Launch app (exe or `py -3 main.py`) — one window, map visible if `overlay.enabled`.
2. Arm/disarm (Ctrl+Shift+A); status line under the map updates.
3. Hall board (if enabled): notes follow travel; no stuck notes on disarm.
4. Scroll Lock hides/shows map; **closing the window** quits and releases MIDI/hooks.
5. `py -3 main.py --send-test` still sends CC/pitch/note without the GUI.
6. `py -3 main.py --console` — Ctrl+C quits with cleanup (dev).

## Debugging tips

- `main.py` / config: enable hook **`debug`** if present (prints `ll vk=… eat=…` in the GUI log or `--console`).
- Stuck notes: hall raw path—check `_held_notes`, `_hall_note_off_from_hook`, filter pass-through key-up backup in `_low_level`.
- Stuck Shift after arm: `_flush_modifiers_to_os` on toggle; Shift is a mapped note when armed.

## When changing behavior

- Update **README.md** if user-visible keys, arm chord, or config keys change.
- Update **this file** only for architecture/invariants agents must keep straight—not for release notes or bug history.
