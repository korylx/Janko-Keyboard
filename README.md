# Linear QWERTY MIDI controller (Windows)

Turns a US QWERTY keyboard into an expressive Janko MIDI controller. MIDI is sent to a [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) virtual port.

**Run this on Windows.**

## Setup & Quick Start

1. Install [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html) and create a port named **`loopMIDI Port`** (or pick your port in **Settings… → MIDI → Port** and restart).
2. Download and run **`LinearQwertyMidi-setup.exe`** from the latest GitHub Release, then launch **Linear QWERTY MIDI** from the Start Menu or desktop shortcut.
3. In your DAW, set the MIDI input to that loopMIDI port.
4. Press **`Ctrl+Shift+A`** at any time to arm/disarm (starts armed), and **`Ctrl+Shift+M`** to show/hide the live keyboard map.

Do not build or run from a git clone unless you are developing — releases are the supported install path.

## What is a Hall-Effect Keyboard?

A **Hall-Effect (HE) keyboard** uses magnetic sensors under each key instead of simple on/off mechanical or membrane switches. Rather than only knowing whether a key is pressed or released, a Hall-Effect keyboard continuously measures **how fast** you strike a key and **how far down** you press it.

This app supports **both** standard keyboards and Hall-Effect keyboards automatically:

- **Standard keyboard (Non-Hall-Effect):** Keys act as fast, responsive triggers using configurable **Non-Hall-Effect Velocity** (`humanize` or `fixed`) plus velocity preset/delta keys, binary sustain, and timed pitch-bend/slide/glide transitions.
- **Compatible Hall-Effect keyboard (Attack Shark R85 HE):** Unlocks real **strike-speed velocity**, **per-key or channel Aftertouch** from finger pressure, **continuous Pitch Bend, CC, and Sustain** from key travel, and **per-key RGB scale lighting** directly on your keyboard's LEDs. *(Currently only tested on the **Attack Shark R85 HE** — send me a message if you have another Hall-Effect keyboard you want to use it with.)*

<details>
<summary><strong>Standard Keyboard (Non-Hall-Effect) Path</strong></summary>

- **Velocity:** Controlled by **Settings… → Non-Hall-Effect Velocity** (`humanize` adds natural variation around your **Baseline** with **Spread** and **Correlation**; `fixed` uses a constant velocity), plus **Velocity Set** and **Velocity Delta** keys in **Settings… → Remap keys**.
- **Sustain & Pitch Bend:** **Space** acts as an on/off sustain pedal (CC 64), and pitch-bend remap keys perform timed or binary bends.
- **Hall-Effect settings:** Automatically greyed out in **Settings…** when no Hall-Effect keyboard is detected.

</details>

<details>
<summary><strong>Hall-Effect Keyboard Path (Attack Shark R85 HE)</strong></summary>

> **Supported hardware:** Currently only tested on the **Attack Shark R85 HE**. Send me a message if you have a different Hall-Effect keyboard you want to use it with!

1. Close Attack Shark **web-driver** tabs or **sharkfin** before starting this app (they can block analog HID).
2. Launch the app and check **Settings… → Hall-Effect Keyboard** to confirm it shows **"Hall-Effect keyboard connected and active."**

### Calibrating strike velocity

In **Settings… → Hall-Effect Keyboard**, you can tune **Actuation raw**, **Stroke max (milliseconds)**, **Use strike calibration**, **Reset velocity calibration**, and shape your velocity response curve:

1. Set **Soft MIDI** and **Hard MIDI** to your desired output velocity range (e.g., `1` to `127`).
2. **Quantile sweep (recommended):** Choose **Bins** (`3`–`15`, default `12`), click **Start sweep**, play **15+ single notes** on a regular key starting as softly as you can reliably actuate and ramping smoothly through medium hits up to your hardest comfortable hit (covering the full range evenly), then click **Finish sweep**. This fits a monotone quantile curve (`p2`–`p98`) while ignoring single extreme outliers.
3. **Softer / Harder:** Click **Softer -10** / **-5** or **Harder +5** / **+10** to nudge mid-range velocities up or down.
4. **Repeat clusters (optional):** If a dynamic level feels inconsistent, click **Start cluster**, strike **3+ notes** at that same intended dynamic, and click **Finish cluster**. The curve flattens where strike-to-strike spread is noisy and expands where control is reliable. Use **Clear clusters** to revert to the base sweep.
5. **Manual curve editor:** On the histogram/curve graph, **drag** any knot handle to adjust its velocity (and signal position for interior knots), **double-click** empty space to add a knot, or **right-click** an interior knot to delete it.
6. Ensure **Use strike calibration** is checked to use your curve (unchecking falls back to the default speed curve).

### Continuous Expression & Keyboard RGB

- **Aftertouch:** Polyphonic or **Channel Aftertouch** driven by key depth past **Aftertouch deadzone**, scaled between **Start %** and **End %**.
- **Continuous Controls:** **Continuous deadzone** sets the travel threshold for continuous CC, pitch bend, and **Space continuous sustain** (CC 64 half-pedaling). **Chord slide smoothing (ms)** smooths continuous slide motion.
- **Scale RGB:** When **RGB** is enabled on the map window, the app uploads a per-key color map to compatible boards: **Cyan** = tonic, **Green** = in-scale, **Red** = out-of-scale, plus distinct colors for **CC**, **Freeze CC**, and **Slide/Glide** keys. Uploads auto-trigger on changes (with a 10 s USB safety cooldown), or you can switch to a manual **Update KB RGB** button in **Settings… → Hall-Effect Keyboard**.

</details>

## Functions

- **Arm / Disarm (`Ctrl+Shift+A`):** Toggles the controller ON or OFF without quitting. Disarming or quitting releases sustain and panics all notes.
- **Live Keyboard Map (`Ctrl+Shift+M`):** Shows/hides the non-focus-stealing map window displaying live note pitches and remapped actions.
- **Note Playback:** Extended whole-tone Janko layout (`1` = C3 at transpose 0; right = +2 semitones, adjacent rows = +1 semitone).
- **Sustain:** **Space** sends MIDI CC 64 (on/off or continuous half-pedal on HE keyboards).
- **Octave & Transpose:** Independent top/bottom row octave offsets in **Settings… → Layout** (or octave-shift keys), plus in-place **Transpose** on the map window (keeps the tonic's physical key position fixed).
- **Velocity:** Strike-speed calibration on HE keyboards; `humanize` / `fixed` + velocity keys on standard keyboards.
- **Pitch Bend, CC & Expression:** Assignable per key in **Settings… → Remap keys**, including nonlinear/whammy curves, Aftertouch, Chord Slide, Legato Glide, and Freeze CC.
- **Scale & RGB:** **Scale**, **Tonic**, and **RGB** on the map window highlight in-scale notes on screen and on compatible HE keyboards.

## MPE, Chord Slide, Legato Glide & Freeze CC

Enable **MPE (channels 2–16)** in **Settings… → MIDI** to assign each held note its own MIDI channel (`2–16`, with channel `1` as master) for per-key aftertouch and wide pitch bends.

> **DAW setup (Ableton Live, etc.):** Enable **MPE** on this MIDI input port in your DAW's MIDI Preferences *and* on your MPE-capable instrument/plugin for MPE, Chord Slide, and Legato Glide to work properly.

- **MPE Chord Slide:** Smoothly pitch-bends held or sustained chord notes into newly pressed target notes over **Chord slide (ms)**. Supports legato chord transitions and sustains gliding voices when sustain is held.
- **Legato Glide:** Hold the Legato Glide key to automatically bend released notes into newly played notes over **Chord slide (ms)** without lifting the glide key between transitions.
  - **Legato glide overlap grace (ms):** Waits briefly before spawning a second voice so slight key overlap glides instead of playing polyphonically.
  - **Finish legato glide on early key release:** When checked (default), a glide already in progress finishes reaching its target even if you release the target key early.
- **Freeze CC:** Press while holding continuous CC keys to lock their current CC values, then release the CC keys. After **Freeze CC grace (ms)**, pressing a frozen CC key back down within **Freeze CC pickup tolerance (MIDI units)** of its locked level smoothly unfreezes and resumes live control.

## Settings & Remap Keys

Click **Settings…** on the map window to configure everything in the UI (changes save automatically; every section has a **Reset** button):

- **MIDI:** Output port, **Low rows channel** / **High rows channel**, **Dual channel**, **Space sustains both rows**, and **MPE (channels 2–16)**.
- **Window:** **Always on top**, **Start armed**, and **Display sharps as flats**.
- **Expression:** **Chord slide (ms)**, **Legato glide overlap grace (ms)**, **Finish legato glide on early key release**, **Freeze CC grace (ms)**, and **Freeze CC pickup tolerance**.
- **Non-Hall-Effect Velocity:** **Mode** (`humanize` / `fixed`), **Baseline**, **Spread**, and **Correlation**.
- **Hall-Effect Keyboard:** Enable/disable HE, **Manual Update KB RGB button**, **Aftertouch**, **Continuous deadzone**, **Chord slide smoothing**, **Space continuous sustain**, and **Strike velocity calibration**.
- **Layout:** Independent **Top rows octave** and **Bottom rows octave** (`-36` to `+48` semitones).
- **Remap keys tab:** Click any key on the map (or open **Settings… → Remap keys**) to assign actions (`pitch`, `octave_shift`, `sustain`, `cc`, `pitch_bend`, `chord_slide`, `legato_glide`, `freeze_cc`, `velocity_set`, `velocity_delta`, or `off`), choose CC curves or binary vs. continuous pitch bend, and manage **Presets**.

<details>
<summary><strong>Default Keymap (extended_janko)</strong></summary>

Whole-tone janko from **`1`** upward (`1` = **C3**, `` ` `` = **Bb2** at transpose 0). **`6`** and **Caps** are both **C4**; **`=`** and **`h`** are both **C5**.

```
` (hold)  1  2  3  4  5  6  7  8  9  0  -  =  Backspace   Bb2 C3  D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4 A#4 C5
Tab     q  w  e  r  t  y  u  i  o  p  [  ]  \           C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4  A4  B4  C#5 D#5
Caps    a  s  d  f  g  h  j  k  l  ;  '  Enter           C4  D4  E4  F#4 G#4 A#4 C5  D5  E5  F#5 G#5 A#5  C6
LShift  z  x  c  v  b  n  m  ,  .  /  RShift             C#4 D#4 F4  G4  A4  B4  C#5 D#5 F5  G5  A5  B5
```

`+` / `}` / `"` are the shifted labels for `=` / `]` / `'`. Any key can be customized in **Settings… → Remap keys**.

</details>

<details>
<summary><strong>Troubleshooting &amp; Tips (Caps Lock, Ghosting, Quit)</strong></summary>

### Caps Lock and global remaps

**Quit AutoHotkey (or similar) before using this app** if the script forces Caps off (`SetCapsLockState "AlwaysOff"`) or uses **CapsLock &** hotkeys. Arm/disarm is **Ctrl+Shift+A** (not Caps). While **armed**, Caps is a MIDI note and is swallowed; cleanup never synthesizes Caps. After quitting this app (and any conflicting remapper), Caps Lock works normally again.

### 3–4 key chords and ghosting

The app sends a note-on as soon as Windows reports a keydown. If a third or fourth note only sounds when you *release* fingers, that is hardware **keyboard matrix ghosting** (2-key or partial 3-key rollover), not a MIDI delay. Switching to an **N-key rollover (NKRO) keyboard** will fix this. Confirm by disarming/quitting, opening Notepad, holding `1` + `w`, and pressing `r` — if `r` does not appear until you lift a key, the keyboard hardware cannot report that combo.

### Quit

Close the app window (GUI), or press **Ctrl+C** in **`--console`** dev mode. Disarm is not required — quit panics notes and releases hooks.

</details>
