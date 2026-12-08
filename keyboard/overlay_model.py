"""Headless keyboard-map labels and US ANSI compact geometry.

Drawing positions are a compact 75% keyboard (16 key-units wide). The text on
each key comes from the active layout, root note, and live transpose / octave
holds — the same helpers the hook uses — so new layout presets in ``keymap`` show up
without overlay changes.
"""

from __future__ import annotations

from dataclasses import dataclass

from keymap import (
    VK_0,
    VK_1,
    VK_2,
    VK_3,
    VK_4,
    VK_5,
    VK_6,
    VK_7,
    VK_8,
    VK_9,
    VK_A,
    VK_B,
    VK_C,
    VK_BACK,
    VK_CAPITAL,
    VK_D,
    VK_E,
    VK_F,
    VK_G,
    VK_H,
    VK_I,
    VK_J,
    VK_K,
    VK_L,
    VK_LSHIFT,
    VK_M,
    VK_N,
    VK_O,
    VK_OEM_1,
    VK_OEM_2,
    VK_OEM_3,
    VK_OEM_4,
    VK_OEM_5,
    VK_OEM_6,
    VK_OEM_7,
    VK_OEM_COMMA,
    VK_OEM_MINUS,
    VK_OEM_PERIOD,
    VK_OEM_PLUS,
    VK_P,
    VK_Q,
    VK_R,
    VK_RETURN,
    VK_RSHIFT,
    VK_S,
    VK_T,
    VK_TAB,
    VK_U,
    VK_V,
    VK_W,
    VK_X,
    VK_Y,
    VK_Z,
    lower_octave_shift_vks_for,
    midi_note,
    apply_bottom_rows_offset,
    offsets_for,
    upper_octave_shift_vks_for,
)

# Winuser.h codes the keymap module does not define.
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21  # Page Up
VK_NEXT = 0x22  # Page Down
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C  # Print Screen
VK_DELETE = 0x2E
VK_LWIN = 0x5B
VK_F1 = 0x70
VK_F2 = 0x71
VK_F3 = 0x72
VK_F4 = 0x73
VK_F5 = 0x74
VK_F6 = 0x75
VK_F7 = 0x76
VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79
VK_F11 = 0x7A
VK_F12 = 0x7B
VK_SCROLL = 0x91
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_FN = 1033

_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_NOTE_FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

TRANSPOSE_UI_MIN = -24
TRANSPOSE_UI_MAX = 24
TRANSPOSE_UI_CHOICES: tuple[str, ...] = tuple(
    f"{n:+d}" for n in range(TRANSPOSE_UI_MIN, TRANSPOSE_UI_MAX + 1)
)


def parse_transpose_ui(label: str) -> int:
    return int(label.strip())
_MINUS = "\u2212"

LAYOUT_WIDTH = 16.0
LAYOUT_HEIGHT = 6.0


@dataclass(frozen=True)
class KeyRect:
    """One key on the compact ANSI drawing, in key-units from the top-left."""

    vk: int
    cap: str
    x: float
    y: float
    w: float
    h: float = 1.0


@dataclass(frozen=True)
class OverlaySnapshot:
    """Plain copy of controller state. Note names are not formatted here."""

    visible: bool
    armed: bool
    layout: str
    root_note: int
    transpose: int
    octave: int
    high_row_octave_offset: int
    lower_row_octave_offset: int
    f1_hold: bool
    f2_hold: bool
    lalt_hold: bool
    fn_hold: bool
    win_hold: bool
    lalt_semitones: int
    lctrl_semitones: int
    rctrl_semitones: int
    left_arrow_semitones: int
    f11_bend: bool
    f12_bend: bool
    down_vks: frozenset[int]
    velocity_presets: tuple[int, ...]
    hall_velocity: bool
    space_cc: int | None
    del_cc: int | None
    pgup_cc: int | None
    pgdn_cc: int | None
    lctrl_cc: int | None
    pgdn_bend: bool
    rctrl_bend: bool
    lctrl_bend: bool
    win_bend: bool
    arrow_mode: str = "transpose"
    arrow_lr_cc: int | None = None
    arrow_ud_cc: int | None = None
    arrow_lr_value: int | None = None
    arrow_ud_value: int | None = None
    bottom_rows_semitones: int = 0
    true_janko: bool = False
    scale_light_enabled: bool = False
    keyboard_rgb_supported: bool = False
    scale_mode: str = "ionian"
    scale_tonic_pc: int = 0
    lock_tonic_position: bool = False
    scale_light_message: str = ""
    scale_fun_keys: bool = False
    pgup_bend: bool = False
    f11_cc: int | None = None
    f12_cc: int | None = None
    nav_delete_action: str = "expression"
    nav_pgup_action: str = "pitch"
    nav_pgdn_action: str = "pitch"
    strike_cal_enabled: bool = False
    strike_cal_midi_soft: int = 45
    strike_cal_midi_hard: int = 108
    strike_cal_signal_soft: float = 0.0
    strike_cal_signal_hard: float = 50.0
    strike_cal_hint: str = ""
    strike_cal_sweep_active: bool = False
    strike_cal_sweep_samples: tuple[float, ...] = ()
    strike_cal_sweep_min_samples: int = 15
    strike_cal_knots: tuple[tuple[float, int], ...] = ()
    strike_cal_cluster_active: bool = False
    strike_cal_cluster_samples: int = 0
    strike_cal_cluster_count: int = 0
    strike_cal_clusters: tuple[tuple[float, float], ...] = ()
    settings_midi_port: str = ""
    settings_midi_channel: int = 0
    settings_dual_channel: bool = True
    settings_channel_high_rows: int = 1
    settings_space_sustain_both: bool = True
    settings_actuation_raw: int = 150
    settings_stroke_max_ms: int = 200
    settings_aftertouch_enabled: bool = True
    settings_aftertouch_deadzone: float = 0.4
    settings_space_pedal_enabled: bool = True
    settings_space_pedal_invert: bool = False
    settings_overlay_always_on_top: bool = False
    settings_start_armed: bool = True
    settings_sharps_as_flats: bool = False


def make_snapshot(**overrides: object) -> OverlaySnapshot:
    """Snapshot with shipped-config defaults; tests override a few fields."""
    base: dict[str, object] = {
        "visible": False,
        "armed": True,
        "layout": "extended_janko",
        "root_note": 46,
        "transpose": 0,
        "octave": 0,
        "high_row_octave_offset": 0,
        "lower_row_octave_offset": 0,
        "f1_hold": False,
        "f2_hold": False,
        "lalt_hold": False,
        "fn_hold": False,
        "win_hold": False,
        "lalt_semitones": 0,
        "lctrl_semitones": 0,
        "rctrl_semitones": 0,
        "left_arrow_semitones": 0,
        "f11_bend": True,
        "f12_bend": True,
        "down_vks": frozenset(),
        "velocity_presets": (40, 55, 70, 85, 100, 115),
        "hall_velocity": True,
        "space_cc": 64,
        "del_cc": 11,
        "pgup_cc": 12,
        "lctrl_cc": None,
        "pgdn_cc": None,
        "pgdn_bend": True,
        "rctrl_bend": False,
        "lctrl_bend": False,
        "win_bend": False,
        "arrow_mode": "transpose",
        "arrow_lr_cc": 14,
        "arrow_ud_cc": 15,
        "arrow_lr_value": None,
        "arrow_ud_value": None,
        "scale_light_enabled": False,
        "scale_mode": "ionian",
        "scale_tonic_pc": 0,
        "scale_light_message": "",
        "scale_fun_keys": False,
        "pgup_bend": False,
        "f11_cc": None,
        "f12_cc": None,
        "nav_delete_action": "expression",
        "nav_pgup_action": "pitch",
        "nav_pgdn_action": "pitch",
    }
    base.update(overrides)
    return OverlaySnapshot(**base)  # type: ignore[arg-type]


def note_name(midi: int, sharps_as_flats: bool = False) -> str:
    """Format pitch spelling; MIDI 60 is C3, matching common DAW note names."""
    pitch = int(midi)
    octave = pitch // 12 - 2
    names = _NOTE_FLATS if sharps_as_flats else _NOTE_NAMES
    return f"{names[pitch % 12]}{octave}"


def octave_zone_semitones(
    raw: int,
    travel: float,
    actuation_raw: int = 200,
    deep: float = 0.7,
) -> int:
    """Semitones for one octave zone.

    One octave starts at ``actuation_raw`` (Left Alt / Right Ctrl only).
    Two octaves starts at ``deep`` hall travel (0..1). Below that raw point is 0.
    """
    if raw < actuation_raw:
        return 0
    if travel >= deep:
        return 24
    return 12


def layout_keeps_daw_modifiers(_layout: str) -> bool:
    """All supported layouts use the same DAW modifier keys while armed."""
    return True


def f_dual_semitone_offsets(
    *, f1_hold: bool, f2_hold: bool, f1_sticky: bool = False
) -> list[int]:
    """F1/F2 hold: parallel notes one octave below / above the primary (top hand)."""
    offsets: list[int] = []
    if f1_hold or f1_sticky:
        offsets.append(-12)
    if f2_hold:
        offsets.append(12)
    return offsets


def dual_midi_notes(primary: int, offsets: list[int]) -> tuple[int, ...]:
    """Extra sounding MIDI notes for octave layers; skips out-of-range and duplicates."""
    seen = {primary}
    out: list[int] = []
    for off in offsets:
        n = primary + off
        if 0 <= n <= 127 and n not in seen:
            out.append(n)
            seen.add(n)
    return tuple(out)


def f_dual_claim_allowed(
    can_claim: bool,
    has_owner: bool,
    is_top_hand: bool,
    offsets: list[int],
) -> bool:
    """Whether the next top-hand note-on may take the single F1/F2 octave layer slot."""
    if has_owner or not can_claim or not is_top_hand or not offsets:
        return False
    return True


def f_dual_can_open_after_f_key(*, has_owner: bool, offsets: list[int]) -> bool:
    """After F1/F2 edge: slot open for first note-on only when no owner and F still held."""
    if has_owner or not offsets:
        return False
    return True


def f_dual_can_claim_after_owner_release(offsets: list[int]) -> bool:
    """After the owning note is no longer sounding (key-up or unsustain) while F may still be held."""
    return bool(offsets)


def _f_upper_semitones(snapshot: OverlaySnapshot) -> int:
    """Left Ctrl is −24. Left Alt is −12. F1/F2 are octave doubles, not transpose."""
    daw = snapshot.armed and layout_keeps_daw_modifiers(snapshot.layout)
    semi = 0
    if daw and snapshot.lctrl_semitones:
        semi -= 24
    if daw and snapshot.lalt_semitones:
        semi -= 12
    return semi


def _upper_hold(snapshot: OverlaySnapshot) -> int:
    return snapshot.high_row_octave_offset + _f_upper_semitones(snapshot)


def _lower_hold(snapshot: OverlaySnapshot) -> int:
    shift = snapshot.lower_row_octave_offset
    if snapshot.armed and layout_keeps_daw_modifiers(snapshot.layout):
        shift += int(snapshot.rctrl_semitones)
        shift += int(snapshot.left_arrow_semitones)
    return shift


def _live_midi(snapshot: OverlaySnapshot, vk: int) -> int | None:
    """Same pitch ``KeyboardController._natural_note`` would send for device 0."""
    offsets = offsets_for(snapshot.layout, true_janko=snapshot.true_janko)
    offsets = apply_bottom_rows_offset(
        offsets,
        snapshot.layout,
        snapshot.bottom_rows_semitones,
    )
    if vk not in offsets:
        return None
    shift = snapshot.transpose + snapshot.octave
    if vk in upper_octave_shift_vks_for(snapshot.layout):
        shift += _upper_hold(snapshot)
    if vk in lower_octave_shift_vks_for(snapshot.layout):
        shift += _lower_hold(snapshot)
    return midi_note(vk, snapshot.root_note, offsets, shift)


def modifier_labels(snapshot: OverlaySnapshot) -> dict[int, str]:
    """Short action for each modifier that is active on this layout and config."""
    labels: dict[int, str] = {}
    if snapshot.scale_fun_keys:
        from scale_fun_keys import (
            COLUMN_NUMBER_VKS,
            COLUMN_Q_VKS,
            SCALE_FUN_VKS,
            scale_fun_row_midis,
        )

        number_midis = tuple(
            _live_midi(snapshot, vk) for vk in COLUMN_NUMBER_VKS
        )
        q_midis = tuple(_live_midi(snapshot, vk) for vk in COLUMN_Q_VKS)
        row = scale_fun_row_midis(
            number_midis,
            q_midis,
            tonic_pc=snapshot.scale_tonic_pc,
            mode=snapshot.scale_mode,
        )
        for i, vk in enumerate(SCALE_FUN_VKS):
            if i >= len(row) or row[i] is None:
                continue
            labels[vk] = note_name(int(row[i]), snapshot.settings_sharps_as_flats)
    else:
        labels.update(
            {
                VK_F1: f"8ve {_MINUS}1",
                VK_F2: "8ve +1",
                VK_F3: f"{_MINUS}oct",
                VK_F4: "+oct",
                VK_F5: f"{_MINUS}oct",
                VK_F6: "+oct",
            }
        )
    if snapshot.space_cc is None:
        labels[VK_SPACE] = "Sustain"
    else:
        labels[VK_SPACE] = f"CC{int(snapshot.space_cc)}"
    del_nav = snapshot.nav_delete_action
    if del_nav in ("pitch", "pitch_up", "pitch_down"):
        labels[VK_DELETE] = "bend"
    elif del_nav == "expression" and snapshot.del_cc is not None:
        labels[VK_DELETE] = f"CC{int(snapshot.del_cc)}"
    elif del_nav == "cc" and snapshot.del_cc is not None:
        labels[VK_DELETE] = f"CC{int(snapshot.del_cc)}"
    pgup_nav = snapshot.nav_pgup_action
    if pgup_nav in ("pitch", "pitch_up"):
        labels[VK_PRIOR] = "bend ↑"
    elif pgup_nav == "pitch_down":
        labels[VK_PRIOR] = "bend ↓"
    elif pgup_nav in ("expression", "cc") and snapshot.pgup_cc is not None:
        labels[VK_PRIOR] = f"CC{int(snapshot.pgup_cc)}"
    if snapshot.lctrl_cc is not None and not layout_keeps_daw_modifiers(snapshot.layout):
        labels[VK_LCONTROL] = f"CC{int(snapshot.lctrl_cc)}"
    pgdn_nav = snapshot.nav_pgdn_action
    if pgdn_nav in ("pitch", "pitch_down"):
        labels[VK_NEXT] = "bend ↓"
    elif pgdn_nav == "pitch_up":
        labels[VK_NEXT] = "bend ↑"
    elif pgdn_nav in ("expression", "cc") and snapshot.pgdn_cc is not None:
        labels[VK_NEXT] = f"CC{int(snapshot.pgdn_cc)}"
    elif pgdn_nav in ("expression", "cc"):
        pass
    elif snapshot.pgdn_bend:
        labels[VK_NEXT] = "bend"
    if snapshot.win_bend:
        labels[VK_LWIN] = "bend"
    if layout_keeps_daw_modifiers(snapshot.layout):
        labels[VK_LCONTROL] = f"{_MINUS}2 oct"
        labels[VK_LMENU] = f"{_MINUS}1 oct"
        labels[VK_RCONTROL] = "+1 oct"
        if not snapshot.hall_velocity:
            labels[VK_RMENU] = "vel"
        if not snapshot.scale_fun_keys and snapshot.hall_velocity:
            labels[VK_F9] = f"{_MINUS}1"
            labels[VK_F10] = "+1"
            if snapshot.f11_bend:
                labels[VK_F11] = "bend"
            if snapshot.f12_bend:
                labels[VK_F12] = "bend"
            preset_vks = (VK_F7, VK_F8)
        else:
            preset_vks = (VK_F7, VK_F8, VK_F9, VK_F10, VK_F11, VK_F12)
        if not snapshot.scale_fun_keys:
            for index, vk in enumerate(preset_vks):
                if index < len(snapshot.velocity_presets):
                    labels[vk] = str(int(snapshot.velocity_presets[index]))
        if snapshot.arrow_mode == "cc":
            lr = snapshot.arrow_lr_cc
            ud = snapshot.arrow_ud_cc
            if lr is not None:
                labels[VK_LEFT] = f"CC{int(lr)}↓"
                labels[VK_RIGHT] = f"CC{int(lr)}↑"
            if ud is not None:
                labels[VK_DOWN] = f"CC{int(ud)}↓"
                labels[VK_UP] = f"CC{int(ud)}↑"
        else:
            labels[VK_LEFT] = "+2 oct"
            labels[VK_UP] = "+oct"
            labels[VK_DOWN] = f"{_MINUS}oct"
    return labels


def key_labels(snapshot: OverlaySnapshot) -> dict[int, tuple[str, str]]:
    """``vk -> (physical cap, note or action)`` for every drawn key."""
    actions = modifier_labels(snapshot)
    labels: dict[int, tuple[str, str]] = {}
    for key in KEYS:
        action = actions.get(key.vk, "")
        if not action:
            midi = _live_midi(snapshot, key.vk)
            if midi is not None:
                action = note_name(midi, snapshot.settings_sharps_as_flats)
        labels[key.vk] = (key.cap, action)
    return labels


def scale_overlay_fills(snapshot: OverlaySnapshot) -> dict[int, str]:
    if not snapshot.scale_light_enabled:
        return {}
    from scale_rgb import overlay_scale_fills

    return overlay_scale_fills(
        layout=snapshot.layout,
        root_note=snapshot.root_note,
        tonic_pc=snapshot.scale_tonic_pc,
        mode=snapshot.scale_mode,
        transpose=snapshot.transpose,
        octave=snapshot.octave,
        bottom_rows_semitones=snapshot.bottom_rows_semitones,
        scale_fun_keys=snapshot.scale_fun_keys,
    )


def status_text(snapshot: OverlaySnapshot) -> str:
    state = "ON" if snapshot.armed else "OFF"
    line = f"{state}   {snapshot.layout}   transpose {snapshot.transpose:+d}"
    if snapshot.visible and not snapshot.armed:
        line += "   (disarmed — re-arm for F-row / notes)"
    if snapshot.scale_light_enabled:
        mode = snapshot.scale_mode.replace("_", " ")
        names = _NOTE_FLATS if snapshot.settings_sharps_as_flats else _NOTE_NAMES
        tonic = names[snapshot.scale_tonic_pc % 12]
        line += f"   scale {tonic} {mode}"
    if snapshot.scale_light_message:
        line += f"   {snapshot.scale_light_message}"
    return line


def _rows() -> tuple[tuple[tuple[int, str, float], ...], ...]:
    """US ANSI compact, 16u per row: main block, F-row, nav, arrows, Fn."""
    return (
        (
            (VK_ESCAPE, "Esc", 1),
            (VK_F1, "F1", 1),
            (VK_F2, "F2", 1),
            (VK_F3, "F3", 1),
            (VK_F4, "F4", 1),
            (VK_F5, "F5", 1),
            (VK_F6, "F6", 1),
            (VK_F7, "F7", 1),
            (VK_F8, "F8", 1),
            (VK_F9, "F9", 1),
            (VK_F10, "F10", 1),
            (VK_F11, "F11", 1),
            (VK_F12, "F12", 1),
            (VK_SNAPSHOT, "PrtSc", 1),
            (VK_SCROLL, "ScrLk", 1),
            (VK_DELETE, "Del", 1),
        ),
        (
            (VK_OEM_3, "`", 1),
            (VK_1, "1", 1),
            (VK_2, "2", 1),
            (VK_3, "3", 1),
            (VK_4, "4", 1),
            (VK_5, "5", 1),
            (VK_6, "6", 1),
            (VK_7, "7", 1),
            (VK_8, "8", 1),
            (VK_9, "9", 1),
            (VK_0, "0", 1),
            (VK_OEM_MINUS, "-", 1),
            (VK_OEM_PLUS, "=", 1),
            (VK_BACK, "Bksp", 2),
            (VK_HOME, "Home", 1),
        ),
        (
            (VK_TAB, "Tab", 1.5),
            (VK_Q, "Q", 1),
            (VK_W, "W", 1),
            (VK_E, "E", 1),
            (VK_R, "R", 1),
            (VK_T, "T", 1),
            (VK_Y, "Y", 1),
            (VK_U, "U", 1),
            (VK_I, "I", 1),
            (VK_O, "O", 1),
            (VK_P, "P", 1),
            (VK_OEM_4, "[", 1),
            (VK_OEM_6, "]", 1),
            (VK_OEM_5, "\\", 1.5),
            (VK_PRIOR, "PgUp", 1),
        ),
        (
            (VK_CAPITAL, "Caps", 1.75),
            (VK_A, "A", 1),
            (VK_S, "S", 1),
            (VK_D, "D", 1),
            (VK_F, "F", 1),
            (VK_G, "G", 1),
            (VK_H, "H", 1),
            (VK_J, "J", 1),
            (VK_K, "K", 1),
            (VK_L, "L", 1),
            (VK_OEM_1, ";", 1),
            (VK_OEM_7, "'", 1),
            (VK_RETURN, "Enter", 2.25),
            (VK_NEXT, "PgDn", 1),
        ),
        (
            (VK_LSHIFT, "LShift", 2.25),
            (VK_Z, "Z", 1),
            (VK_X, "X", 1),
            (VK_C, "C", 1),
            (VK_V, "V", 1),
            (VK_B, "B", 1),
            (VK_N, "N", 1),
            (VK_M, "M", 1),
            (VK_OEM_COMMA, ",", 1),
            (VK_OEM_PERIOD, ".", 1),
            (VK_OEM_2, "/", 1),
            (VK_RSHIFT, "RShift", 1.75),
            (VK_UP, "Up", 1),
            (VK_END, "End", 1),
        ),
        (
            (VK_LCONTROL, "LCtrl", 1.25),
            (VK_LWIN, "Win", 1.25),
            (VK_LMENU, "LAlt", 1.25),
            (VK_SPACE, "Space", 6.25),
            (VK_RMENU, "RAlt", 1),
            (VK_FN, "Fn", 1),
            (VK_RCONTROL, "RCtrl", 1),
            (VK_LEFT, "Left", 1),
            (VK_DOWN, "Down", 1),
            (VK_RIGHT, "Right", 1),
        ),
    )


def _build_keys() -> tuple[KeyRect, ...]:
    keys: list[KeyRect] = []
    seen: set[int] = set()
    for y, row in enumerate(_rows()):
        x = 0.0
        for vk, cap, width in row:
            if vk in seen:
                raise RuntimeError(f"duplicate overlay key vk={vk:#x}")
            seen.add(vk)
            keys.append(KeyRect(vk=vk, cap=cap, x=x, y=float(y), w=width))
            x += width
        if abs(x - LAYOUT_WIDTH) > 1e-9:
            raise RuntimeError(f"overlay row {y} is {x}u, expected {LAYOUT_WIDTH}")
    return tuple(keys)


KEYS: tuple[KeyRect, ...] = _build_keys()
KEY_BY_VK: dict[int, KeyRect] = {key.vk: key for key in KEYS}
