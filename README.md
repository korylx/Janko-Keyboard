# <img src="keyboard/docs/silt_icon.png" alt="Silt" width="32" align="absmiddle" /> Silt

**[Download for Windows (`Silt-setup.exe`)](https://github.com/korylx/Silt-Janko/releases/latest/download/Silt-setup.exe)**

Turns a US QWERTY keyboard into an expressive Janko MIDI controller. **Windows only.**

---

## Setup Instructions

1. **Download & install:** Run **[Silt-setup.exe](https://github.com/korylx/Silt-Janko/releases/latest/download/Silt-setup.exe)** and launch **Silt** (if Windows SmartScreen shows *"Windows protected your PC"*, click **More info → Run anyway**). Requires **64-bit Windows 11 25H2 or later** with Windows Update current. The app creates its own MIDI port; no separate loopback install is needed. Leave Windows MIDI in the normal Windows MIDI Services mode (not Legacy MIDI mode).
2. **Arm / Disarm (`Ctrl+Shift+A`):** The app starts **armed** on launch (keys send MIDI instead of typing; during the first-launch Setup Guide it stays disarmed until you finish). Press **`Ctrl+Shift+A`** to **disarm** whenever you want to type normally.
3. **Configure your DAW (Ableton Live, etc.):**
   - Launch **Silt** once so Windows can create the port. The port stays available when the app is closed. If the port is missing after a reboot, launch the app once before opening Ableton.
   - Open your **DAW settings** via **Options → Settings… (`Ctrl+,`)** → **Link, Tempo & MIDI → Input Ports**:

   ![Ableton Live Options -> Settings](keyboard/docs/ableton_options_settings.png)

   - Find **`Silt`** under **Input Ports** and enable **Track**, **Remote**, and **MPE**. If **`Silt Out`** also appears, leave that port off.

   ![Ableton Live Input Ports — enable Track, Remote, and MPE on Silt](keyboard/docs/ableton_silt_midi.png)

   - Some instruments/plugins may also require enabling **MPE** in their own settings.
4. **Show / hide map (`Ctrl+Shift+M`):** Press **`Ctrl+Shift+M`** at any time to toggle the live keyboard map window.

*(Developers building from source can run from `keyboard/`; end users should use the installer above.)*

---

## Controls & Features

- **Janko Keymap:** Each key to the right moves up **+2 semitones**; adjacent rows offset by **+1 semitone** (`1` = C3 at transpose 0). The live map shows every key's current pitch or action.
- **Sustain:** **Space** sends MIDI sustain (CC 64) — on/off on standard keyboards, or continuous half-pedal on Hall-Effect keyboards. Remap any key to **Sustain** and choose **Both rows**, **Low rows channel**, or **High rows channel**. Unmapped **Space** sustains both Dual channel rows. In Dual channel, **Low rows** is the top hand and **High rows** is the bottom hand; a note released while that row's sustain is down stays held until the sustain ends, and CC 64 is sent on each targeted row channel.
- **Octave & Transpose:** Shift top and bottom rows independently in **App settings → Layout**, or use **Transpose** on the map window to shift pitch in place without moving the tonic key.
- **Scale & RGB:** Use **Scale**, **Tonic**, and **RGB** on the map window to highlight in-scale notes on screen (and on compatible Hall-Effect keyboard LEDs).
- **Remap Keys & Presets:** Click any key on the map (or open **App settings → Remap keys**) to assign **Sustain**, **Pitch bend**, **CC** (including nonlinear/whammy curves), **Chord slide**, **Legato glide**, **Freeze CC**, **Octave shift**, or **Velocity** actions (`v = velocity`, e.g., `v=70` sets velocity and `v+24` / `v-24` shifts it), or switch presets.
- **MPE Chord Slide:** Hold a chord → press and hold the **Slide** key (`Left Arrow` on HE, `Right Shift` on standard) → play the next chord → release **Slide** to bend the whole chord smoothly. (On HE keyboards, pressing **Slide** deeper smoothly controls the bend.)
- **Legato Glide:** Hold the **Glide** key (`Right Shift` on HE, `Left Arrow` on standard) → play a note → play the next note as you release the first → release **Glide**. Every released note automatically glides into the next.
- **Freeze CC:** Press while holding CC keys to lock their values; release, then press back near the locked level to unfreeze and resume control.

On first launch, the app automatically chooses **Hall-Effect Default** if a compatible Hall-Effect keyboard is connected, or **Non-Hall Effect default** for standard keyboards.

---

## App Settings Reference

Click **Settings…** on the map window to open **App settings** (changes save automatically; every section has a **Reset** button):

- **MIDI:** Output port, **Low rows channel** / **High rows channel**, **Dual channel** (top-hand notes on the low-rows channel, bottom-hand notes including Caps, Shift, and Enter on the high-rows channel), and **MPE (channels 2–16)**. Dual channel and MPE are alternative modes. Sustain row targets are set on each **Sustain** key in **Remap Keys**.
- **Window:** **Always on top**, **Start armed**, and **Display sharps as flats**.
- **Expression:** **Chord slide (ms)**, **Legato glide overlap grace (ms)**, **Finish legato glide on early key release**, **Freeze CC grace (ms)**, and **Freeze CC pickup tolerance**.
- **Non-Hall-Effect Velocity:** **Mode** (`humanize` or `fixed`), **Baseline**, **Spread**, and **Correlation** (used when no Hall-Effect keyboard is active).
- **Hall-Effect Keyboard:** **Aftertouch**, **Continuous deadzone**, **Chord slide smoothing**, **Space continuous sustain**, **Manual Update KB RGB button**, and **Strike velocity calibration**.
- **Layout:** Independent **Top rows octave** and **Bottom rows octave** offsets.

---

## Hardware Paths, Calibration & Details

<details>
<summary><strong>What is a Hall-Effect Keyboard? (Standard vs. Hall-Effect)</strong></summary>

A **Hall-Effect (HE) keyboard** uses magnetic sensors under each key instead of simple on/off switches, continuously measuring **how fast** you strike a key and **how far down** you press it.

- **Standard keyboards (Non-Hall-Effect):** Work out of the box using **Non-Hall-Effect Velocity** (`humanize` / `fixed` + velocity keys), binary sustain, and timed pitch-bend/slide/glide transitions. Hall-Effect options are automatically greyed out in **App settings**.
- **Compatible Hall-Effect keyboards (Attack Shark R85 HE):** Unlock strike-speed velocity, per-key or channel Aftertouch, continuous Pitch Bend / CC / Sustain, and per-key RGB scale lighting directly on the keyboard. *(Currently only tested on the **Attack Shark R85 HE** — send me a message if you have another Hall-Effect keyboard you want to use it with.)*

</details>

<details>
<summary><strong>Hall-Effect Setup &amp; Strike Velocity Calibration</strong></summary>

1. Close Attack Shark **web-driver** tabs before starting this app (they can block analog HID).
2. Open **App settings → Hall-Effect Keyboard** and confirm it says **"Hall-Effect keyboard connected and active."**

### Calibrating strike velocity

1. Set **Soft MIDI** and **Hard MIDI** to your desired output range (e.g., `1` to `127`).
2. **Quantile sweep (recommended):** Set **Bins** (default `12`), click **Start sweep**, play **15+ single notes** on a regular key ramping smoothly from your softest reliable touch through medium hits to your hardest comfortable hit, then click **Finish sweep**.
3. **Fine-tuning:** Use **Softer / Harder** buttons to nudge the curve, **Start cluster** (3+ repeats at one dynamic) to pin inconsistent levels, or drag/double-click/right-click knots directly on the graph.
4. Ensure **Use strike calibration** is checked.

</details>

<details>
<summary><strong>Default Keymap (extended_janko)</strong></summary>

```
` (hold)  1  2  3  4  5  6  7  8  9  0  -  =  Backspace   Bb2 C3  D3  E3  F#3 G#3 A#3 C4  D4  E4  F#4 G#4 A#4 C5
Tab     q  w  e  r  t  y  u  i  o  p  [  ]  \           C#3 D#3 F3  G3  A3  B3  C#4 D#4 F4  G4  A4  B4  C#5 D#5
Caps    a  s  d  f  g  h  j  k  l  ;  '  Enter           C4  D4  E4  F#4 G#4 A#4 C5  D5  E5  F#5 G#5 A#5  C6
LShift  z  x  c  v  b  n  m  ,  .  /  RShift             C#4 D#4 F4  G4  A4  B4  C#5 D#5 F5  G5  A5  B5
```

Any key can be customized in **App settings → Remap keys**.

</details>

<details>
<summary><strong>Troubleshooting (Caps Lock, Ghosting, Quitting)</strong></summary>

- **Caps Lock / AutoHotkey:** Quit AutoHotkey scripts that force Caps Lock state or bind `CapsLock &` hotkeys before using this app. Arm/disarm is `Ctrl+Shift+A` (not Caps Lock).
- **3–4 key chords not registering (ghosting):** If a 3rd or 4th note only triggers after lifting a finger, that is hardware **keyboard matrix ghosting** (2-key or partial 3-key rollover). Switching to an **N-key rollover (NKRO) keyboard** fixes this.
- **Quitting:** Close the map window (`X`), or press `Ctrl+C` in `--console` mode. Closing the window automatically releases sustain and panics all notes.

</details>
