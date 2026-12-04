# Linear QWERTY MIDI controller (Windows)

Turns a US QWERTY keyboard into a MIDI controller. Layouts: **extended_janko** (shipped in `config.json`), **janko**, **musescore**, **repeating_janko**, **diatonic**, and **column**. MIDI is sent to a [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) virtual port.

**Run this with Windows Python, not inside WSL.** The hook and MIDI APIs are Win32-only.

## Setup

### End users (portable app)

1. **Windows installer (easiest):** run **`LinearQwertyMidi-setup.exe`** at the **top of this repository** (same folder as this README). Then use the Start Menu / desktop shortcut.
2. Install [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html), create a port named **`loopMIDI Port`** (or change `port` in `config.json` after install to match).
3. In your DAW, set MIDI input to that loopMIDI port. With `"dual_channel": true`, use **two tracks** on the same loopMIDI input: one with **MIDI To** channel 1 (chords: number+Q), one with channel 2 (lead: A+Z). Turn **All Channels** off on those tracks so each synth only hears its row.
4. **Portable folder instead:** unzip or build `keyboard\dist\LinearQwertyMidi\` and run **`LinearQwertyMidi.exe`** there (`config.json` lives beside the exe).
5. **Quit** by closing the app window (notes are panicked and hooks are released).

### Developers (Python from source)

1. Install [Python 3](https://www.python.org/downloads/) for Windows.
2. loopMIDI + DAW steps as above.
3. From the **`keyboard`** folder: double-click **`run.bat`** (uses `pythonw.exe` when present, otherwise `py -3` and detaches the console). **`run-console.bat`** keeps a cmd window for debugging. No extra pip packages at runtime (stdlib + ctypes only).
4. **`py -3 main.py --send-test`** or **`send-test.bat`** — MIDI test without arming.

To **prove MIDI is leaving this app** (does not need arm): use **`--send-test`**. In Ableton, CC test shows in MIDI Map only if the loopMIDI input has **Track** and **Remote** checked (Preferences → Link, Tempo & MIDI). Track alone is enough for notes, not for mapping CCs.

**Build the Windows exe** (requires PyInstaller on the build machine only): `keyboard\packaging\build.bat` → `keyboard\dist\LinearQwertyMidi\` (runs import checks + `verify_dist` before you ship). Zip the **whole** `LinearQwertyMidi` folder for end users. Installer: [Inno Setup 6](https://jrsoftware.org/isinfo.php), then `keyboard\packaging\build-installer.bat` → **`LinearQwertyMidi-setup.exe`** in the **repo root** (tracked in git). PyInstaller output stays in `keyboard\dist\`.

If the windowed exe fails on startup, check **`LinearQwertyMidi-crash.log`** next to the exe (missing `config.json` is copied automatically from the bundle when possible).

## Playing

- **Ctrl + Shift + A** arms or disarms the controller (tap **A** while holding left Ctrl and Shift; works ON or OFF). Shipped **`"start_armed": true`** — the app starts **ON**; use the same chord to disarm. Plain **Caps Lock** is unchanged.
- When **OFF**, keys type normally except the **Ctrl+Shift+A** chord (that **A** keydown/keyup pair is swallowed).
- When **ON**, mapped note keys (including `` ` `` on **extended_janko**), Tab, Caps, Shifts, Enter, Backspace, **\\**, Space, F-keys, **LAlt** / **RCtrl** (octave holds), **LCtrl**, **Fn**, Win keys, and arrow keys are swallowed so they do not type into the DAW (unless `different_midi_channels_per_keyboard` is on — see Two keyboards). MIDI is sent from that same hook. **Fn** and **Win** are swallowed and do nothing.
- **`layout`: `"musescore"`** — see [musescore](#musescore) below (fewer swallowed keys than DAW layouts).
- **Space** = MIDI sustain (CC 64), or when `"space_pedal"` is enabled with HE, **continuous CC 64** from key travel (half pedaling) instead of on/off sustain.
- **Razer/side mouse buttons (while ON):** default **mouse 5** = number+Q, **mouse 4** = A+Z. Swap `mouse_xbutton_low_rows` / `mouse_xbutton_high_rows` if reversed. Clicks are swallowed while armed. **Dual channel on:** each button sends real CC 64 on that row’s MIDI channel (synth sustain). Space and the low-row button both pedal the chord channel; lifting one leaves sustain on if the other is still down. **Dual channel off:** software hold by row (note-off deferred until that button lifts) because one channel cannot split a hardware pedal.
- **Left Alt** (hold) = top rows **−1 oct** (key down, not hall depth). **Left Ctrl** (hold) = top rows **−2 oct**. Holding both does not stack the same step twice. **F1** / **F2** (hold) add a parallel note one octave below / above on the top hand (see F-keys table). **Right Alt** = velocity deltas when HE is off. **Right Ctrl** (hold) = bottom rows **+1 oct**. **Left arrow** (hold) = bottom rows **+2 oct**. **Fn** and **Win** have no musical mapping.
- **Function keys (while ON)** — see table below. With **`scale_fun_keys`: true** (default on **extended_janko**), see [Scale fun keys](#scale-fun-keys) instead.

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

When `"scale_fun_keys": true` and the layout is not **musescore**, **Esc–F6** play overlay scale degrees an octave below the **`1`–`7`** columns. **Tonic placement:** find the column where overlay **Tonic** appears on **`1`** or **`q`**, **`2`** or **`w`**, … **`7`** or **`u`**; that column’s F-key (Esc for `1|q`, F1 for `2|w`, etc.) plays **degree 1**; neighbors carry degrees 2–7 around the row. Example: **C** major with tonic on `1|q` → Esc=C2, F1=D2, …; tonic **D** on `2|w` → F1=D2, Esc=C♯2, …. F-row RGB is in-scale only (no red).

- **Alt+F1** still toggles **sticky −12** on the top hand; plain **F1** is the **`2`** column bass (no hold-unison on F1/F2).
- **F7/F8** tap ±12 on the **top** row (replaces F3/F4). **F9/F10** tap ±12 on the **bottom** row (replaces F5/F6).
- With hall effect, **F11/F12** send **CC** (`f11_cc` / `f12_cc` in config) instead of pitch; **F7–F12** are not velocity presets.
- **PgUp** / **PgDn** = fixed pitch bend up / down (`pgup_pitch` / `pgdn_pitch`, `fixed_bend`); **Del** unchanged CC.

Set `"scale_fun_keys": false` to restore the legacy F-row table above.

- **Arrow keys:** **Left** (hold) = bottom rows **+2 oct** at note-on. Up/down = ±1 octave on **this** keyboard only (overlay + playing pitch; does not re-flash scale RGB). **Right** is unused in transpose mode. **Global transpose** (all keyboards): overlay **Transpose** dropdown or **F9**/**F10** (±1 semitone when hall effect is on). While armed, **Win+1** = transpose mode (default); **Win+2** = CC mode on arrows (hall-rate CC). Left/down → 0; right/up → 127. Newer press wins when both in a pair are held.
- **Mouse, while ON:** **Up/down** → CC 11 expression if `mouse_cc_y` is set (`null` disables). **Left/right** → pitch bend if `mouse_pitch_bend` is true. **Scroll wheel:** pitch bend (with snap) only when `mouse_wheel_pitch` is `true`; default **`false`** sends `mouse_wheel_cc` instead (default 1). Middle-click latch applies only in wheel pitch mode.

On disarm or quit, sustain is released and all notes are panicked.

## Keyboard map

The app window draws a US ANSI compact keyboard. Each key shows its physical name and its current mapping. Note keys show the live pitch (`D3`, `F#4`), including transpose, the octave for the first keyboard, and hold-octave. Modifier keys show a short action (`−2 oct`, `Sustain`, `CC11`, `bend`). Keys that are down are highlighted. A one-line **status** under the map shows arm state, velocity, and octave holds. **Closing the window quits the application.**

**Scroll Lock** shows or hides the map at any time, armed or not. That key is swallowed, so the DAW does not see it.

```json
"overlay": { "enabled": true, "always_on_top": true }
```

`enabled` is the initial visibility. If `overlay` is missing, or a field is missing, that field is off. `always_on_top` keeps the map above the DAW. The window does not take keyboard focus.

**Scale / RGB (R85 HE):** use the overlay **Scale**, **Tonic**, and **RGB** controls to highlight in-scale keys on the physical keyboard; see [docs/scale_rgb.md](docs/scale_rgb.md). Requires `hall_effect.enabled` and USB.

## Keymaps

Set `"layout"` in `config.json` to `"extended_janko"`, `"true_janko_extended"`, `"janko"`, … **`root_note`** is the MIDI number for key **`1`** (shipped **50 = D3** on `1` for extended layouts). Other layouts use **`1`** the same way.

### true_janko_extended

Same **`1`–`0` / `q`–`]` / Tab** lattice as **extended_janko** (`` ` `` = hold top **−1 oct**, like F2). Bottom hand … with `root_note` **50**, **Caps = D3** (same as **`1`**), …

### extended_janko (shipped `config.json`)

Whole-tone janko from **`1`** upward (`root_note` **50** → **D3** on `1`). **`` ` ``** = hold **−1 oct** on top rows (same as **F2**). **Left Alt** = top-row **−1 oct**. **Left Ctrl** = top-row **−2 oct**. **Right Ctrl** = bottom-row **+1 oct** (hold). **Left arrow** = bottom-row **+2 oct** (hold). Modifier keys are notes. **`6`** and **Caps** are both **C4**; **`=`** and **`h`** are both **C5**.

```
` (hold)  1  2  3  4  5  6  7  8  9  0  -  =  Backspace   D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4 A#4  C5  D5
Tab     q  w  e  r  t  y  u  i  o  p  [  ]  \           C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4  A4  B4  C#5 D#5
Caps    a  s  d  f  g  h  j  k  l  ;  '  Enter           C4  D4  E4  F#4 G#4 A#4 C5  D5  E5  F#5 G#5 A#5  C6
LShift  z  x  c  v  b  n  m  ,  .  /  RShift             C#4 D#4 F4  G4  A4  B4  C#5 D#5 F5  G5  A5  B5
```

`+` / `}` / `"` are the shifted labels for `=` / `]` / `'`.

### diatonic (C major)

C major: **`1`=C … `7`=B, `8`=C** an octave up. **`q` is that same C as `8`**. Each lower row starts on the previous row’s 8th key (another repeated C).

```
Number:  1 2 3 4 5 6 7 8 9 0 - =     C  D  E  F  G  A  B  C  D  E  F  G
Q:       q w e r t y u i o p [ ]     C  D  E  F  G  A  B  C  D  E  F  G   (q = same C as 8)
A:       a s d f g h j k l ; '       C  D  E  F  G  A  B  C  D  E  F
Z:       z x c v b n m , . /         C  D  E  F  G  A  B  C  D  E
```

### column

Physical columns `1qaz`, `2wsx`, `3edc`, … **Down = +1 semitone. Right = +4 (major third).** One octave is three columns: with `root_note` 48, `1` = C3 and `4` = C4.

Major scale: **`1 a 2 w x e c 4`**. Major triad: `1 2 x`. Same shapes slide down-right.

```
     1    2    3    4    5    6    7    8    9    0    -    =
     q    w    e    r    t    y    u    i    o    p    [    ]
     a    s    d    f    g    h    j    k    l    ;    '
     z    x    c    v    b    n    m    ,    .    /

     C3   E3   G#3  C4   E4   G#4  C5   E5   G#5  C6   E6   G#6
     C#3  F3   A3   C#4  F4   A4   C#5  F5   A5   C#6  F6   A6
     D3   F#3  A#3  D4   F#4  A#4  D5   F#5  A#5  D6   F#6
     D#3  G3   B3   D#4  G4   B4   D#5  G5   B5   D#6  G6
```

### janko

Same row, one key right = **+2 semitones**. Number vs Q (and Z vs A) = **+1 semitone**. A/Z are **one octave above** number/Q (`a` = same pitch as `7`). With `root_note` **48**, `1` is **C3** and `a` is **C4**.

```
Number:  1 2 3 4 5 6 7 8 9 0 - =     C3  D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4 A#4
Q:       q w e r t y u i o p [ ]     C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4  A4  B4
A:       a s d f g h j k l ; '       C4  D4  E4  F#4 G#4 A#4 C5  D5  E5  F#5 G#5 A#5
Z:       z x c v b n m , . /         C#4 D#4 F4  G4  A4  B4  C#5 D#5 F5  G5  A5  B5
```

`+` / `}` / `"` are the shifted labels for `=` / `]` / `'`.

### musescore

Same key map as **janko** (four rows only — no `` ` ``/Tab/Caps/Shifts/Enter/Backspace/`\`). `root_note` is MIDI for **`1`**. Recommended config: `"dual_channel": false`, `"velocity": { "mode": "fixed", "fixed": { "default": 80 } }`.

**While armed (musescore only)**

| Input                        | Action                                                                                            |
| ---------------------------- | ------------------------------------------------------------------------------------------------- |
| **Ctrl + Shift + A**         | Arm / disarm                                                                                      |
| **Space**                    | Sustain (CC 64)                                                                                   |
| **F1** / **F2** (hold)       | Top hand: **one** note at a time gets octave below / above (first note-on after hold)             |
| **F3** / **F4** (tap)        | Top rows: persistent **−12** / **+12** per press (stacks; cleared on disarm)                      |
| **F5** / **F6** (tap)        | Bottom rows: persistent **−12** / **+12** per press (stacks; cleared on disarm)                   |
| **LCtrl** / **RCtrl** (hold) | Bottom rows (`a`–`'` … `z`–`/`): **RCtrl +1 oct** at note-on (LCtrl → CC 13 when `lctrl_cc` + HE) |
| Note keys                    | MIDI pitch from layout                                                                            |

**Not used in musescore (pass through to MuseScore or inactive)**

| Removed vs DAW layout                                             | Notes                                                                                                              |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| **Insert** / **Win+Caps** / **Win+Esc** / **Scroll Lock** toggles | Removed; use Ctrl + Shift + A                                                                                      |
| **Win**                                                           | Normal when disarmed; swallowed only while **armed** (keyup always to OS)                                          |
| **Left / Right Alt**                                              | No velocity humanize; keys go to MuseScore                                                                         |
| **F7**–**F12**                                                    | No velocity presets                                                                                                |
| **Arrow keys**                                                    | No transpose ±1 or per-keyboard octave (MuseScore gets arrows)                                                     |
| **Mouse** (all)                                                   | No low-level mouse hook: no expression CC, pitch bend, wheel CC/pitch, middle-click latch, side-button row sustain |
| **dual_channel**                                                  | Not a hook change — use `false` so one staff gets one MIDI channel                                                 |
| **different_midi_channels_per_keyboard**                          | Same as other layouts; typically off                                                                               |

**Layout keys not in map** (never MIDI notes): Tab, Shifts, Enter, Backspace, `\` on **extended_janko**. **Caps** is a normal note key there (not part of the arm chord).

### repeating_janko

Same whole-tone Janko as above, but the lower two rows **repeat** the upper two instead of sitting two octaves higher. **`asdfg` = `12345`**, **`qwert` = `zxcvb`**. Q/Z are still +1 semitone vs number/A.

```
Number:  1 2 3 4 5 6 7 8 9 0 - =     C3  D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4 A#4
Q:       q w e r t y u i o p [ ]     C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4  A4  B4
A:       a s d f g h j k l ; '       C3  D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4
Z:       z x c v b n m , . /         C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4
```

## Config (`config.json`)

| Field                                  | Meaning                                                                                                                                                                                                                             |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `port`                                 | loopMIDI port name (exact match, or a unique substring)                                                                                                                                                                             |
| `layout`                               | `"extended_janko"` (shipped), `"true_janko_extended"`, `"janko"`, …                                                                                                                                                                 |
| `arm_chord_vk`                         | Single letter/digit or VK int for **Ctrl+Shift+** arm/disarm (default **`"a"`**)                                                                                                                                                    |
| `start_armed`                          | If **true** (shipped default), controller starts armed; **Ctrl+Shift+A** disarms                                                                                                                                                    |
| `root_note`                            | MIDI for **`` ` ``** on extended layouts ( **`1`** = root + 2 ). Shipped **46** → **`` ` `` = Bb2**, **`1` = C3** with transpose **0** in the overlay.                                                                              |
| `bottom_rows_semitones`                | Added to every bottom-hand pitch (A–Z row and Caps/LShift/Return/RShift on extended layouts). Shipped **2** (whole tone up)                                                                                                         |
| `channel`                              | MIDI channel 0–15 (0 = channel 1). Chordal rows (number+Q) always use this.                                                                                                                                                         |
| `dual_channel`                         | If `true`, A+Z notes use `channel_high_rows` on the **same** loopMIDI port. Shipped **false** so one synth still sees every row.                                                                                                    |
| `different_midi_channels_per_keyboard` | If `true`, each physical keyboard gets its own MIDI channel (lazy: first board that plays, then the next). **Note keys are not swallowed** — focus Notepad or this console, not Ableton. Shipped **false**.                         |
| `channel_high_rows`                    | Lead channel 0–15 when dual is on (1 = MIDI channel 2). Mouse expression, pitch bend, and wheel CC go here. The high-row mouse button sends CC 64 here. Panic still goes to **both**.                                               |
| `space_sustain_both`                   | Dual channel only. If `true` (default), Space sends CC 64 on chord **and** lead. If `false`, Space is chord-only.                                                                                                                   |
| `mouse_cc_y`                           | CC for vertical mouse (11 = Expression); `null` to disable                                                                                                                                                                          |
| `mouse_pitch_bend`                     | If `true`, horizontal mouse is pitch bend                                                                                                                                                                                           |
| `mouse_sensitivity`                    | CC units per vertical mouse count (default **0.4**)                                                                                                                                                                                 |
| `mouse_pitch_sensitivity`              | Pitch-bend units per horizontal mouse count (default **24**; center 8192)                                                                                                                                                           |
| `mouse_wheel_pitch`                    | If `true`, wheel is spring pitch bend (not CC). Default **`false`**.                                                                                                                                                                |
| `mouse_wheel_pitch_sensitivity`        | Pitch units per wheel notch (default **512**; range 0–16383, center 8192).                                                                                                                                                          |
| `mouse_wheel_pitch_snap_ms`            | Idle ms before pitch snaps to center unless the wheel button is held (default **120**).                                                                                                                                             |
| `mouse_wheel_cc`                       | CC for scroll wheel when `mouse_wheel_pitch` is `false` (default **1**); `null` to disable                                                                                                                                          |
| `mouse_wheel_sensitivity`              | CC units per wheel notch when pitch mode is off (default **8**; one notch ≈ 120 raw)                                                                                                                                                |
| `mouse_xbutton_low_rows`               | Side button for number+Q sustain (`4` or `5`). Shipped **5**                                                                                                                                                                        |
| `mouse_xbutton_high_rows`              | Side button for A+Z sustain (`4` or `5`). Shipped **4**                                                                                                                                                                             |
| `velocity.mode`                        | `"humanize"` (default) or `"fixed"` (used when `hall_effect.enabled` is false)                                                                                                                                                      |
| `velocity.left_alt`                    | Mean delta while **Left Alt** is held. Default **-12**                                                                                                                                                                              |
| `velocity.right_alt`                   | Mean delta while **Right Alt** is held (right wins if both). Default **12**                                                                                                                                                         |
| `velocity.presets`                     | Six base levels for **F7–F12** taps (sticky). Shipped: `[40, 55, 70, 85, 100, 115]`                                                                                                                                                 |
| `velocity.humanize.mean`               | Starting base level when the app starts. Default **80**                                                                                                                                                                             |
| `velocity.humanize.sd`                 | Gaussian spread (σ) around base when Alt is up; also accepts `spread`. Default **10**                                                                                                                                               |
| `velocity.humanize.correlation`        | 0 = independent samples; ~0.65 = smoother phrase-to-phrase variation. Default **0.65**                                                                                                                                              |
| `velocity.fixed.default`               | **fixed** mode: starting base level. Default **80**                                                                                                                                                                                 |
| `hall_effect.enabled`                  | **`false`** (default): humanize/fixed only. **`true`**: note velocity and optional aftertouch/CC from key travel (Attack Shark R85 HE / RY5088)                                                                                     |
| `hall_effect.board_id`                 | USB identity reply (R85 HE = **3123**)                                                                                                                                                                                              |
| `hall_effect.vid` / `pid`              | USB IDs (R85 HE = **0x3151** / **0x5029**)                                                                                                                                                                                          |
| `hall_effect.actuation_raw`            | Raw threshold for **note-on** (unchanged by velocity tuning)                                                                                                                                                                        |
| `hall_effect.strike_window_ms`         | Ms of raw history for **strike speed** (Δraw / time → velocity). Default **12**. Shorter = needs a sharper press for the same vel                                                                                                   |
| `hall_effect.speed_raw_per_ms_full`    | Raw units/ms that maps to **max** speed contribution (default **35**). **Lower** = easier to hit high velocity on fast presses                                                                                                      |
| `hall_effect.raw_note_on`              | If `true` (default), **note-on/off follow analog** (`actuation_raw` / `release_raw` in the poll loop). The hook only swallows OS key events — it does **not** send note-off on Windows key-up (held notes sustain until raw drops). |
| `hall_effect.release_raw`              | Hysteresis: re-arm when `raw ≤ release_raw` (default **8**)                                                                                                                                                                         |
| `hall_effect.release_confirm_ms`       | **Note-off** after raw stays `≤ release_raw` this long while still sounding (default **20** ms). **`0`** = immediate. Watchdog runs every poll; sustain while raw stays above release.                                              |
| `hall_effect.exchange_delay_ms`        | Ms slept around each HID SetFeature/GetFeature (**0** = no added delay; was used for firmware timing)                                                                                                                               |
| `hall_effect.log_interval_ms`          | HE trace rate while keys move or are held (default **50** ms)                                                                                                                                                                       |
| `hall_effect.poll_interval_ms`         | Extra sleep **after each** vendor HID poll (default **0**). Values like **300** mean ~3 polls/sec and stale travel — leave at **0**.                                                                                                |
| `hall_effect.travel_max_raw`           | Full-scale raw for `t=1.0` (default **0** = auto from observed `max_raw`, ~730 on R85). **4096** crushes travel/depth when the ADC only reaches ~729.                                                                               |
| `hall_effect.input_mode`               | **`auto`** (try RongYuan-style HID input stream, fall back to feature poll), **`stream`**, or **`feature`**                                                                                                                         |
| `hall_effect.log`                      | Print poll stats + `he …` travel lines                                                                                                                                                                                              |

**Diagnose poll rate / hook vs raw (Windows):** `py -3 attackshark_analog.py --bench-key 0x31 --seconds 10` — hold the `1` key; summary shows poll Hz, raw changes on slot 7, and whether hook key-down reads `raw=0` while the next 20 ms sees real travel. Unit tests (no hardware): `py -3 test_hall_single_key.py`.
| `hall_effect.velocity.min` / `max` | Strike MIDI velocity floor/ceiling |
| `hall_effect.velocity.speed_weight` / `depth_weight` | Blend fast press vs depth past actuation (renormalized; default **0.55 / 0.45**) |
| `hall_effect.velocity.deadzone` / `curve` | Strike velocity mapping only |
| `aftertouch.enabled` | Polyphonic aftertouch from travel while keys are held (needs `hall_effect.enabled`) |
| `aftertouch.min_change` | Minimum pressure change before sending aftertouch (default **2**) |
| `aftertouch.deadzone` | Normalized deadzone on 0..1 span after raw floor (default **0.2**, same idea as `del_cc`) |
| `aftertouch.deadzone_raw` | ADC units above `raw_min` before pressure rises; `null` = **`rest_raw + 6`** |
| `aftertouch.raw_min` | ADC floor (default `hall_effect.rest_raw`) |

With HE aftertouch enabled, the hook sends **both** poly key pressure (`0xAn`, per note) and **channel pressure** (`0xDn`, one value per MIDI channel). Channel pressure follows the **last note-on** that is still held on that channel (mono “last key wins” while that key stays down). Synths that mishandle poly AT can use channel pressure; both are sent so you can test what your instrument prefers.
| `del_cc.enabled` | While armed, **Delete** sends CC from key pressure (needs HE reader); swallowed when active |
| `del_cc.cc` | Control number (default **11** expression) |
| `del_cc.channel` | MIDI channel or `null` for lead row channel |
| `del_cc.deadzone` | Extra normalized deadzone on 0..1 span after raw floor (default **0** for CC) |
| `del_cc.deadzone_raw` | ADC units above `raw_min` before CC rises; `null` = **`rest_raw + 6`** (~18 on R85). Lower if CC stays 0 too long; raise if rest bleeds into CC |
| `del_cc.debug` | Log each CC change: raw, floor, t, value (also when global `debug` or `hall_effect.log`) |
| `del_cc.raw_min` | ADC floor for CC mapping (default `hall_effect.rest_raw`) |

Per-press peak + board travel scale set CC full range; **CC 0** on key up and when `raw ≤ release_raw` while held.

| `scale_fun_keys` | **true** on **extended_janko** (default): Esc–F6 scale degrees; F7–F12 remap (see [Scale fun keys](#scale-fun-keys)) |
| `nav_keys.page_up` / `page_down` | **Overlay / map defaults**: `off`, `expression` (Del only), `cc`, `pitch_up`, `pitch_down`. CC numbers for PgUp/PgDn come from the overlay spinboxes (defaults **12** / **13**), not separate `pgup_cc` config |
| `pgup_pitch.*` | Hall travel profile for **Page Up** when action is **Bend up** (overlay overrides `fixed_bend` at runtime) |
| `f11_cc` / `f12_cc` | **F11** / **F12** hall CC when `scale_fun_keys` (replaces `f11_pitch` / `f12_pitch`) |
| `pgdn_pitch.enabled` | **Page Down** → continuous pitch bend from hall travel (needs HE reader) |
| `pgdn_pitch.semitones` | Legacy config key (ignored); full press sends max bend up from center |
| `pgdn_pitch.direction` | Optional `"up"` / `"down"` (PgDn default up) |
| `pgdn_pitch.channel` | MIDI channel or `null` for lead row channel |
| `pgdn_pitch.deadzone` / `deadzone_raw` / `debug` | Same meaning as `del_cc` |
| `space_pedal.enabled` | **Space** → continuous **CC 64** (half pedaling) from hall travel instead of binary sustain |
| `space_pedal.cc` | Control number (default **64** sustain) |
| `space_pedal.invert` | If **true**, CC is **127 − value** (rest → 127, full press → 0). Binary sustain (when hall space is off) is also inverted: up = on, down = off. Default **false** |
| `space_pedal.sustain_off_cc` | Software **`_sustained`** treated as **off** when mapped CC ≤ this (default **0**). Does **not** control F1 −12; outgoing MIDI CC unchanged. |
| `space_pedal.sustain_on_cc` | Software sustain **on** when mapped CC ≥ this (default **8**). Hysteresis above `sustain_off_cc`. |
| `space_pedal.chord_change_window_ms` | Lookback for **\|ΔCC\|** at top-hand note-on (default **50**). HE `space_pedal` only. |
| `space_pedal.chord_change_cc_delta` | Min **\|ΔCC\|** in that window to treat as chord change (default **14**). Tune with `space_pedal.debug` if needed. |
| `lctrl_cc.enabled` | **Left Ctrl** → continuous CC from hall travel (default CC **13**) on layouts other than **extended_janko**. Shipped **false** |
| `lctrl_cc.*` | Same fields as `del_cc` |
| `octave_zones.actuation_raw` | Legacy (ignored): **Right Ctrl** is a fixed **+1 oct** hold. Shipped **200** |
| `octave_zones.deep` | Legacy (ignored). Shipped **0.90** |
| `arrow_cc.lr_cc` / `arrow_cc.ud_cc` | Control numbers for **Win+2** arrow CC mode (left/right axis vs up/down axis). Shipped **14** / **15** |
| `arrow_cc.channel` | MIDI channel or `null` for lead row channel |
| `arrow_cc.rate` | Max CC change per second at **full** hall depth in CC mode (default **80**); shallow presses scale down via `depth_exponent` / `depth_ratio` |
| `arrow_cc.deadzone` | Normalized deadzone on raw→depth span (same field as `del_cc`; default **0**) |
| `arrow_cc.depth_exponent` / `arrow_cc.depth_ratio` | Applied after hall depth (same raw span as `del_cc`); power curve and rate floor **`rate/depth_ratio`** → **`rate`** |
| `arrow_cc.initial_lr` / `arrow_cc.initial_ud` | Starting integrator levels (default **64**) |
| `arrow_cc.deadzone` / `deadzone_raw` / `raw_min` / `debug` | Same meaning as `del_cc` (needs hall reader for depth rate) |
| `lctrl_pitch.enabled` | Unused. Left Ctrl is not pitch bend. Shipped **false** |
| `rctrl_pitch.enabled` | Unused. Right Ctrl is a bottom-row **+1 oct** hold. Shipped **false** |
| `win_pitch.enabled` | Unused. Win is swallowed while armed and has no mapping. Shipped **false** |
| `f11_pitch.enabled` | Hall effect: **F11** → pitch bend **down** from that key’s travel. Shipped **true** |
| `f12_pitch.enabled` | Hall effect: **F12** → pitch bend **up** from that key’s travel. Shipped **true** |
| `f11_pitch.binary` / `f12_pitch.binary` | If **true**, full bend only (no hall curve). Default **false** |

**Bottom row octave (hold):** **Right Ctrl** **+1 oct**, **Left arrow** **+2 oct** (key-down holds, not hall depth). **Left Alt** is top-row **−1 oct**. **Left Ctrl** is top-row **−2 oct**. **F1** / **F2** add octave-below / octave-above doubles on the top hand while held. Note-on still uses `hall_effect.actuation_raw`.

**Base level** is set by **F7–F8** when hall effect is on (**F9**/**F10** transpose, F11/F12 bend), otherwise **F7–F12** (or starts at `humanize.mean` / `fixed.default`). Humanize randomizes around it (or fixed plays it exactly) when Alt is not held. Restart the app to reset base to `mean` / `default`.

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

#### Faster input (HallJoy vs this app)

This app uses the **RY5088 vendor feature path** HallJoy documents for Attack Shark **board 3123**: repeated **HidD_SetFeature / HidD_GetFeature** on **`ffff:0002`**, **one matrix page (32 keys) per loop** (~100+ Hz effective on page 0). That is **not** the keyboard’s marketing “8 kHz” rate.

Some RongYuan keyboards expose a **separate high-rate path**: **HID input reports** on **ffff:0001** (32-byte, overlapped **ReadFile** — HallJoy `rongyuan_stream`). HallJoy uses that when admitted; **board 3123 (R85 HE) stays on feature poll in HallJoy**, but the same USB product may still expose the stream interface.

This app **attempts** stream input when `hall_effect.input_mode` is **`auto`** or **`stream`** (paired **ffff:0002** control + **ffff:0001** input, enable cmd **0x1b**, parse per HallJoy). **`auto`** falls back to feature poll if stream is missing or fails. On Windows:

- `py -3 attackshark_analog.py --list-hid` — look for `stream_input` on **in=32** usage **ffff:0001**
- `py -3 attackshark_analog.py --probe-stream` — 5s stream-only test; prints **`stream_samples_per_s`** (press keys hard during the 5s)
- With `hall_effect.log: true`, stream mode prints **`stream_hz≈N`** once per second (valid depth packets/s while you play)

Set **`"input_mode": "feature"`** to skip stream probing. Close Attack Shark web driver / HallJoy when testing stream (they may hold the control interface).

ML velocity from context is planned in `research/projects/velocity-prediction/PLAN.md` (future `velocity.mode`).

| `debug` | If `true`, log every note-key down/up. Leave **false** while playing — console I/O adds latency. |

Startup prints every WinMM output so you can fix a name mismatch.

### Caps Lock and global remaps

**Quit AutoHotkey (or similar) before using this app** if the script forces Caps off (`SetCapsLockState "AlwaysOff"`) or uses **CapsLock &** hotkeys. That pattern fights this hook when Caps is a MIDI note and often looks like “Caps Lock is broken” until AHK exits (reboot is unnecessary once AHK is gone).

Arm/disarm is **Ctrl+Shift+A** — **Caps is not the arm key**. While **armed**, Caps is a **MIDI note**, so the hook **swallows** Caps; Windows may not see normal Caps press/release pairs. Cleanup **never synthesizes Caps** (injected Caps can desync toggle state).

After you **quit this app** (and any conflicting remapper), Caps Lock should work from the physical key. **Disarm before quit** and avoid holding Caps when exiting. If Caps still fails after quitting **both** this app and AHK, **sign out or reboot once**.

## Two keyboards

Default: every board is MIDI on **one** channel (`channel` in config). Mapped keys are swallowed so Ableton can stay focused.

Set `"different_midi_channels_per_keyboard": true` to give each physical board its own MIDI channel (first key from a board claims the next slot). Windows can only report which board sent a key if that key is **not** swallowed, so in this mode **do not focus Ableton** while playing — click Notepad or this console. If Ableton is focused, **A** will still arm automation. Ctrl+Shift+A still arms from the hook.

`"dual_channel"` is a **row** split (number+Q vs A+Z) on each board’s channel pair, independent of this flag.

## 3–4 key chords and ghosting

The app sends a note-on as soon as Windows reports a keydown. It does not wait for keyup. If a third or fourth note only sounds when you _release_ fingers, Windows probably never saw that keydown — typical **keyboard matrix ghosting** (2-key or partial 3-key rollover), not a MIDI queue.

`1+w+r` is a common ghost on membrane/laptop boards (keys on the same matrix rectangle). Adjacent keys on one row (`1+2+3`) often work; diagonals often do not.

**Confirm without this app:** disable the controller (or quit it), open Notepad, hold `1` and `w`, then press `r`. If `r` does not type until you lift a key, the hardware cannot report that combo. A full-NKRO keyboard (many mechanical boards, or a dedicated MIDI controller) will.

With `"debug": true` in `config.json`, a real chord prints three `key down` lines _while fingers are still down_. A ghost prints two downs, then `r`'s down only after another key's `up`.

## Quit

Close the app window (GUI), or **Ctrl+C** in **`--console`** dev mode. Disarm is not required — quit panics notes and releases hooks.
