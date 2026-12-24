# Linear QWERTY MIDI controller (Windows)

Turns a US QWERTY keyboard into a MIDI controller. Layouts: **`extended_janko`** (shipped) and **`janko`**, plus optional **`true_janko`** for closer-hand (“compact” extended or repeating four-row) voicing. MIDI is sent to a [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) virtual port.

\*\*Run this with Windows

## Setup

### End users

1. Install [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) and create a port named **`loopMIDI Port`** (or select your port in **Settings… → MIDI → Port** and restart the app).
2. On GitHub, open this repo’s **Releases** tab and download **`LinearQwertyMidi-setup.exe`** from the latest release. Run the installer, then launch **Linear QWERTY MIDI** from the Start Menu or desktop shortcut.
3. In your DAW, set the MIDI input to that loopMIDI port.

Do not build or run the app from a git clone unless you are developing it — releases are the supported install path.

## Playing

- **Ctrl + Shift + A** arms or disarms the controller (tap **A** while holding left Ctrl and Shift; works ON or OFF). The app starts **ON** by default (toggle in **Settings… → Window → Start armed on launch**); use the same chord to disarm. Plain **Caps Lock** is unchanged.
- When **OFF**, keys type normally except the **Ctrl+Shift+A** chord (that **A** keydown/keyup pair is swallowed).
- When **ON**, mapped note keys (including `` ` `` on **extended_janko**), Tab, Caps, Shifts, Enter, Backspace, **\\**, Space, F-keys, **LAlt** / **RCtrl** (octave holds), **LCtrl**, **Fn**, Win keys, and arrow keys are swallowed so they do not type into the DAW. MIDI is sent from that same hook. **Fn** and **Win** are swallowed and do nothing.
- **Space** = MIDI sustain (CC 64), or when **Space half-pedal (hall)** is enabled in **Settings… → Expression**, **continuous CC 64** from key travel instead of on/off sustain.
- **Razer/side mouse buttons (while ON):** **mouse 5** and **mouse 4** are row sustain helpers. Clicks are swallowed while armed.
- **Left Alt** (hold) = top rows **−1 oct** (key down, not hall depth). **Left Ctrl** (hold) = top rows **−2 oct**. Holding both does not stack the same step twice. **F1** / **F2** (hold) add a parallel note one octave below / above on the top hand (see F-keys table). **Right Alt** = velocity deltas when HE is off. **Right Ctrl** (hold) = bottom rows **+1 oct**. **Left arrow** (hold) = bottom rows **+2 oct**. **Fn** and **Win** have no musical mapping.
- **Function keys (while ON)** — on the default **extended_janko** layout, see [Scale fun keys](#scale-fun-keys); otherwise see the table below.

| Key                           | Action                 | Affects                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ----------------------------- | ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **F1** (hold)                 | Top-hand octave double | One top-hand note at a time: **first note-on after the slot is open** gets primary **plus** **−12 semitones** (hit bass first in chords). While **sustain** holds the prior chord, **only primaries** on new top keys (extensions). **HE Space:** if **\|ΔCC64\|** in the last `chord_change_window_ms` ≥ `chord_change_cc_delta` on that top-hand attack, add **another −12** and leave the previous −12 ringing — **not** while the owner key is still **physically held** (pedal-only sustain is OK). Otherwise single-slot rules apply. **Alt+F1** = **sticky** (−8ve always on); **F1** (no Alt) exits sticky. Binary Space has no motion path. |
| **F2** (hold)                 | Top-hand octave double | Same slot rules — primary **plus** **+12 semitones** on that one key until sustain releases and it is no longer held                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **LAlt** (hold)               | Top-row temp pitch     | **−1 oct** (−12 at note-on) on the single note                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **LCtrl** (hold)              | Top-row temp pitch     | **−2 oct** (−24 at note-on) on the single note                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **F3** / **F4** (tap)         | Top-row persistent     | Same keys — **−12** / **+12** per press (stacks; cleared on disarm)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **F5** / **F6** (tap)         | Bottom-hand persistent | **`a`–`'`, `z`–`/`, Caps / LShift / RShift / Enter** — **−12** / **+12** per press (stacks; cleared on disarm)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| **RCtrl** (hold)              | Bottom-hand temp pitch | **+1 oct** at note-on                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **Left arrow** (hold)         | Bottom-hand temp pitch | **+2 oct** at note-on                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **F7**–**F8** (tap, HE on)    | Velocity               | First two `velocity.presets`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **F9** / **F10** (tap, HE on) | Transpose              | Global **−1** / **+1** semitone                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| **F7**–**F12** (tap, HE off)  | Velocity               | Sticky base from `velocity.presets`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **F11** (hold)                | Pitch bend down        | Hall effect only. Travel on **F11** → max bend down. Without HE, F11 is a velocity preset                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **F12** (hold)                | Pitch bend up          | Hall effect only. Travel on **F12** → max bend up. Without HE, F12 is a velocity preset                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

On laptops, enable **Fn lock** or use **Fn+F1** if the F-row sends brightness/volume instead of F1.

### Scale fun keys

When `"scale_fun_keys": true` on **extended_janko**, **Esc–F6** play overlay scale degrees an octave below the **`1`–`7`** columns. **Tonic placement:** find the column where overlay **Tonic** appears on **`1`** or **`q`**, **`2`** or **`w`**, … **`7`** or **`u`**; that column’s F-key (Esc for `1|q`, F1 for `2|w`, etc.) plays **degree 1**; neighbors carry degrees 2–7 around the row. Example: **C** major with tonic on `1|q` → Esc=C2, F1=D2, …; tonic **D** on `2|w` → F1=D2, Esc=C♯2, …. F-row RGB is in-scale only (no red).

- **Alt+F1** still toggles **sticky −12** on the top hand; plain **F1** is the **`2`** column bass (no hold-unison on F1/F2).
- **F7/F8** tap ±12 on the **top** row (replaces F3/F4). **F9/F10** tap ±12 on the **bottom** row (replaces F5/F6).
- With hall effect, **F11/F12** send **CC** (`f11_cc` / `f12_cc` in config) instead of pitch; **F7–F12** are not velocity presets.
- **PgUp** / **PgDn** = fixed pitch bend up / down (`pgup_pitch` / `pgdn_pitch`, `fixed_bend`); **Del** unchanged CC.

Set `"scale_fun_keys": false` to restore the legacy F-row table above.

- **Arrow keys:** **Left** (hold) = bottom rows **+2 oct** at note-on. Up/down = ±1 octave on **this** keyboard only (overlay + playing pitch; does not re-flash scale RGB). **Right** is unused in transpose mode. **Global transpose** (all keyboards): overlay **Transpose** dropdown or **F9**/**F10** (±1 semitone when hall effect is on). While armed, **Win+1** = transpose mode (default); **Win+2** = CC mode on arrows (hall-rate CC). Left/down → 0; right/up → 127. Newer press wins when both in a pair are held.
- **Mouse, while ON (off by default in shipped config):** **Up/down** → CC 11 expression if `mouse_cc_y` is set (`null` disables). **Left/right** → pitch bend if `mouse_pitch_bend` is true. **Scroll wheel:** pitch bend (with snap) only when `mouse_wheel_pitch` is `true`; default **`false`** sends `mouse_wheel_cc` instead (default 1). Middle-click latch applies only in wheel pitch mode. Side buttons for row sustain stay enabled.

On disarm or quit, sustain is released and all notes are panicked.

## Keyboard map

The app window draws a US ANSI compact keyboard. Each key shows its physical name and its current mapping. Note keys show the live pitch (`D2`, `F#3`, …) using the same octave names as most DAWs (MIDI 60 = C3), including transpose, per-keyboard octave, and hold-octave. Modifier keys show a short action (`−2 oct`, `Sustain`, `CC11`, `bend`). Keys that are down are highlighted. A one-line **status** under the map shows arm state, velocity, and octave holds. **Closing the window quits the application.**

**Scroll Lock** shows or hides the map at any time, armed or not. That key is swallowed, so the DAW does not see it.

```json
"overlay": { "enabled": true, "always_on_top": true }
```

`enabled` is the initial visibility. If `overlay` is missing, or a field is missing, that field is off. `always_on_top` keeps the map above the DAW. The window does not take keyboard focus.

**Scale / RGB (R85 HE):** use the map window **Scale**, **Tonic**, and **RGB** for in-scale highlights (plus **Transpose** to shift pitch in place without moving the tonic's physical key position); see [docs/scale_rgb.md](docs/scale_rgb.md). By default, RGB updates automatically on scale/remap changes; you can switch to a manual **Update KB RGB** button in **Settings… → Hall-Effect Keyboard**.

## MPE, Chord Slide, Legato Glide & Freeze CC

Enable **MPE (channels 2–16)** in **Settings… → MIDI** to assign each held note its own MIDI channel (`2–16`, with channel `1` as master) for per-key aftertouch and wide pitch bends (`mpe_pb_range`, default `48` semitones).

> **DAW setup (Ableton Live, etc.):** Enable **MPE** on this MIDI input port in your DAW's MIDI Preferences *and* on your MPE-capable instrument/plugin for MPE, Chord Slide, and Legato Glide to work properly.

- **MPE Chord Slide (`chord_slide` remap key):** Smoothly pitch-bends every note of a held or sustained chord into newly pressed target notes over **Chord slide (ms)** (with optional **Chord slide smoothing (ms)**). Supports legato chord transitions without releasing the first chord first, and sustains gliding voices when Space sustain is held.
- **Legato Glide (`legato_glide` remap key):** Hold the Legato Glide key to automatically bend released notes into newly played notes over **Chord slide (ms)** without lifting the glide key between transitions.
  - **Legato glide overlap grace (ms):** Waits briefly before spawning a second voice so slight key overlap glides instead of playing polyphonically.
  - **Finish legato glide on early key release:** When checked (default), a glide already in progress finishes reaching its target even if you release the target key early.
- **Freeze CC (`freeze_cc` remap key):** Press while holding continuous CC keys to lock their current CC values, then release the CC keys. After **Freeze CC grace (ms)**, pressing a frozen CC key back down within **Freeze CC pickup tolerance (MIDI units)** of its locked level smoothly unfreezes and resumes live control.

## Settings, Remap Keys & Strike Calibration

Click **Settings…** on the main map window to configure the controller without editing any files (changes save automatically; every section has a **Reset** button):

- **MIDI:** Pick the loopMIDI **Port** (applies after restart), set **Low rows channel** / **High rows channel**, toggle **Dual channel** (split low vs. high rows onto two channels), toggle **Space sustains both rows (off = low rows only)**, and toggle **MPE (channels 2–16)**.
- **Window:** Toggle **Always on top**, **Start armed**, and **Display sharps as flats**.
- **Expression:** Configure **Chord slide (milliseconds)**, **Legato glide overlap grace (milliseconds)**, **Finish legato glide on early key release**, **Freeze CC grace (milliseconds)**, and **Freeze CC pickup tolerance (MIDI units)**.
- **Non-Hall-Effect Velocity:** Choose **Mode** (`humanize` or `fixed`), **Baseline**, **Spread**, and **Correlation** when no Hall-Effect keyboard is active.
- **Hall-Effect Keyboard:** Toggle **Hall-Effect keyboard enabled** and **Manual Update KB RGB button (disable auto-flash)**, configure **Aftertouch** / **Channel Aftertouch** / **Aftertouch deadzone** / **Start %** / **End %**, **Continuous deadzone**, **Chord slide smoothing (milliseconds)**, **Space continuous sustain**, and **Invert Space**. (Greyed out automatically when no Hall-Effect keyboard is connected.)
- **Layout:** Adjust **Top rows octave** and **Bottom rows octave** offsets independently (`-36` to `+48` semitones).
- **Remap keys tab:** Click any key on the map (or open **Settings… → Remap keys**) to assign actions (`pitch`, `octave_shift`, `sustain`, `cc`, `pitch_bend`, `chord_slide`, `legato_glide`, `freeze_cc`, `velocity_set`, `velocity_delta`, or `off`), choose CC curves (including whammy-style nonlinear curves) or binary vs. continuous pitch bend, and save/load **Presets**. CC, Freeze CC, and Slide/Glide keys are color-coded in both the overlay and HE keyboard RGB.

### Calibrating Hall-effect strike velocity

When a Hall-effect keyboard is active, **Settings… → Hall-Effect Keyboard** includes **Actuation raw**, **Stroke max (milliseconds)**, **Use strike calibration**, **Reset velocity calibration**, and an interactive velocity curve editor:

1. Set **Soft MIDI** and **Hard MIDI** to your desired output velocity range (e.g. `1` to `127`).
2. **Quantile sweep (recommended):** Choose **Bins** (`3`–`15`, default `12`), click **Start sweep**, play **15+ single notes** on a regular key starting as softly as you can reliably actuate and ramping smoothly through medium hits up to your hardest comfortable hit (covering the full range evenly), then click **Finish sweep**. This fits a monotone quantile curve (`p2`–`p98`) while ignoring single extreme outliers.
3. **Softer / Harder:** Click **Softer -10** / **-5** or **Harder +5** / **+10** to nudge mid-range velocities up or down.
4. **Repeat clusters (optional):** If a dynamic level feels inconsistent, click **Start cluster**, strike **3+ notes** at that same intended dynamic, and click **Finish cluster**. Repeat for as many levels as needed—the curve automatically flattens where strike-to-strike spread is noisy and expands where control is reliable. Use **Clear clusters** to revert to the base sweep.
5. **Manual curve editor:** On the histogram/curve graph, **drag** any knot handle to adjust its velocity (and signal position for interior knots), **double-click** empty space to add a knot, or **right-click** an interior knot to delete it.
6. Ensure **Use strike calibration** is checked to use your curve (unchecking falls back to the default speed curve).

## Keymaps

Set `"layout"` to **`extended_janko`** (full keyboard, shipped) or **`janko`** (four rows: `1`–`0`, `q`–`]`, `a`–`'`, `z`–`/`). Set **`"true_janko": true`** for closer-hand voicing:

| `layout`           | `true_janko: false`                            | `true_janko: true`                                      |
| ------------------ | ---------------------------------------------- | ------------------------------------------------------- |
| **extended_janko** | Spread bottom hand (+ `bottom_rows_semitones`) | Compact bottom (−1 oct + whole tone vs spread extended) |
| **janko**          | Bottom hand **+12** (classic janko)            | Bottom rows **repeat** top-row pitches (`a` = `1`, …)   |

**`root_note`:** MIDI for **grave** `` ` `` on **extended_janko** (`1` = root + 2 semitones). On **janko**, MIDI for **`1`**. Shipped **46** → `` ` `` = **Bb2**, **`1`** = **C3** with transpose 0.

### extended_janko (shipped `config.json`)

Whole-tone janko from **`1`** upward (`root_note` **50** → **D3** on `1`). **`` ` ``** = hold **−1 oct** on top rows (same as **F2**). **Left Alt** = top-row **−1 oct**. **Left Ctrl** = top-row **−2 oct**. **Right Ctrl** = bottom-row **+1 oct** (hold). **Left arrow** = bottom-row **+2 oct** (hold). Modifier keys are notes. **`6`** and **Caps** are both **C4**; **`=`** and **`h`** are both **C5**.

```
` (hold)  1  2  3  4  5  6  7  8  9  0  -  =  Backspace   D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4 A#4  C5  D5
Tab     q  w  e  r  t  y  u  i  o  p  [  ]  \           C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4  A4  B4  C#5 D#5
Caps    a  s  d  f  g  h  j  k  l  ;  '  Enter           C4  D4  E4  F#4 G#4 A#4 C5  D5  E5  F#5 G#5 A#5  C6
LShift  z  x  c  v  b  n  m  ,  .  /  RShift             C#4 D#4 F4  G4  A4  B4  C#5 D#5 F5  G5  A5  B5
```

`+` / `}` / `"` are the shifted labels for `=` / `]` / `'`.

With **`true_janko`: true** on extended, the bottom hand is pulled closer (e.g. **Caps** matches **`1`** pitch; **`a`** is still a whole step above **`1`**). **`bottom_rows_semitones`** still shifts the lower-hand keys and stacks with compact mode.

### janko

Same row, one key right = **+2 semitones**. Number vs Q (and Z vs A) = **+1 semitone**. A/Z are **one octave above** number/Q (`a` = same pitch as `7`). With `root_note` **48**, `1` is **C3** and `a` is **C4**.

```
Number:  1 2 3 4 5 6 7 8 9 0 - =     C3  D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4 A#4
Q:       q w e r t y u i o p [ ]     C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4  A4  B4
A:       a s d f g h j k l ; '       C4  D4  E4  F#4 G#4 A#4 C5  D5  E5  F#5 G#5 A#5
Z:       z x c v b n m , . /         C#4 D#4 F4  G4  A4  B4  C#5 D#5 F5  G5  A5  B5
```

`+` / `}` / `"` are the shifted labels for `=` / `]` / `'`.

With **`true_janko`: true** on janko, **`asdfg`** matches **`12345`** pitches and **`qwert`** matches **`zxcvb`** (Q/Z still +1 semitone vs number/A).

**Layout keys not in map (janko only):** Tab, Caps, Shifts, Enter, Backspace, `` ` ``, `\`. **extended_janko** maps those as notes.

### Hall-effect keyboard (optional)

**Without HE:** leave `"hall_effect": { "enabled": false }` and use `"velocity": { "mode": "humanize" }` or `"fixed"` (shipped default).

**With Attack Shark R85 HE**, set:

```json
"hall_effect": {
  "enabled": true,
  "board_id": 3123,
  "vid": 12625,
  "pid": 20521,
  "velocity": { "min": 1, "max": 127, "deadzone": 0.02, "curve": "linear" }
}
```

(`vid` **12625** = USB **0x3151**, `pid` **20521** = **0x5029**. Keep `"velocity.mode": "humanize"` or `"fixed"` for preset/F7–F12 base level; travel overrides note-on velocity when HE is on.)

Optional while HE is on: `"aftertouch"`, `"del_cc"`, `"space_pedal"`, `"lctrl_cc"`, `"f11_pitch"`, `"f12_pitch"`, `"pgup_pitch"`, `"pgdn_pitch"`. They only work when the reader starts successfully (startup prints `Hall-effect reader OK`). **Right Ctrl** and **Left arrow** are key-down holds and do not use hall depth. **Left Alt** and **Left Ctrl** are key-down holds and do not use hall depth.

Steps:

1. Validate with [HallJoy](https://github.com/PashOK7/HallJoy): Input Overlay should show **independent** travel on several keys at once.
2. Close Attack Shark **web-driver** tabs before starting this app (they can block analog HID).
3. Restart: `py -3 main.py`. Status shows **`velocity=raw_strike note=raw≥…`** when armed. **Note-on/off** follow `actuation_raw` / `release_raw` in the hall poll loop (no intentional note delay). Keys are swallowed so they do not type into the DAW.

**Note lifecycle (long-term):** **Note-on** when `raw ≥ actuation_raw`. **Note-off** when `raw ≤ release_raw` for **`release_confirm_ms`** (watchdog every poll). Hook key-up does not cut notes. **Disarm** = panic. No `GetAsyncKeyState` note-off (unreliable with swallowed hooks).

**Velocity:** **speed** = Δraw over `strike_window_ms` plus **depth** past `actuation_raw` (`speed_weight` / `depth_weight`). **Aftertouch / Delete CC:** live travel while held.

Poll path details: feature poll on RY5088 (`attackshark_analog.py`); optional stream mode via `hall_effect.input_mode` in code defaults.

| `debug` | If `true`, log every note-key down/up. Leave **false** while playing — console I/O adds latency. |

Startup prints every WinMM output so you can fix a name mismatch.

### Caps Lock and global remaps

**Quit AutoHotkey (or similar) before using this app** if the script forces Caps off (`SetCapsLockState "AlwaysOff"`) or uses **CapsLock &** hotkeys. That pattern fights this hook when Caps is a MIDI note and often looks like “Caps Lock is broken” until AHK exits (reboot is unnecessary once AHK is gone).

Arm/disarm is **Ctrl+Shift+A** — **Caps is not the arm key**. While **armed**, Caps is a **MIDI note**, so the hook **swallows** Caps; Windows may not see normal Caps press/release pairs. Cleanup **never synthesizes Caps** (injected Caps can desync toggle state).

After you **quit this app** (and any conflicting remapper), Caps Lock should work from the physical key. **Disarm before quit** and avoid holding Caps when exiting. If Caps still fails after quitting **both** this app and AHK, **sign out or reboot once**.

## 3–4 key chords and ghosting

The app sends a note-on as soon as Windows reports a keydown. It does not wait for keyup. If a third or fourth note only sounds when you _release_ fingers, Windows probably never saw that keydown — typical **keyboard matrix ghosting** (2-key or partial 3-key rollover), not a MIDI queue.

`1+w+r` is a common ghost on membrane/laptop boards (keys on the same matrix rectangle). Adjacent keys on one row (`1+2+3`) often work; diagonals often do not.

**Confirm without this app:** disable the controller (or quit it), open Notepad, hold `1` and `w`, then press `r`. If `r` does not type until you lift a key, the hardware cannot report that combo. A full-NKRO keyboard (many mechanical boards, or a dedicated MIDI controller) will.

With `"debug": true` in `config.json`, a real chord prints three `key down` lines _while fingers are still down_. A ghost prints two downs, then `r`'s down only after another key's `up`.

## Quit

Close the app window (GUI), or **Ctrl+C** in **`--console`** dev mode. Disarm is not required — quit panics notes and releases hooks.

---

## Advanced: `config.json` (options not in Settings)

Most users should use **Settings…** instead of editing `config.json`. Only the options below have no UI control yet:

| Section / Key | Purpose |
| --- | --- |
| `layout` / `true_janko` / `root_note` / `bottom_rows_semitones` | Switch between `extended_janko` and `janko`, toggle compact `true_janko`, or shift base pitch / bottom-hand semitone offset. |
| `scale_fun_keys` / `arm_chord_vk` | Toggle Esc–F12 scale-degree mode (`true` by default on `extended_janko`), or change the **Ctrl+Shift+** arm/disarm key (default `"a"`). |
| `velocity.*` | Non-HE velocity mode (`"humanize"` / `"fixed"`), `left_alt` / `right_alt` deltas, `presets` (F7–F12), and humanize `mean` / `sd` / `correlation`. |
| `hall_effect.enabled` / `board_id` / `vid` / `pid` / `release_raw` / `release_confirm_ms` / `raw_note_on` / `log` | Enable/identify an Attack Shark R85 HE (or compatible RY5088) board, tune note-off hysteresis, or log raw travel. |
| `key_remaps` / `mpe_pb_range` | Per-key remap overrides (editable in **Settings… → Remap keys**) and MPE pitch-bend range in semitones (default `48`). |
| `mouse_cc_y` / `mouse_pitch_bend` / `mouse_wheel_*` / `mouse_xbutton_*` | Enable mouse-motion CC/pitch bend, configure scroll-wheel pitch/CC, or swap side-button row sustain (`4` vs `5`). |
| `debug` | Set `true` to log every key down/up event (useful for diagnosing keyboard matrix ghosting; leave `false` while playing). |
