"""Low-level keyboard hook: notes, sustain, velocity Alts, Ctrl+Shift+arm toggle."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections import deque
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from aftertouch_channel import last_held_key_in_order
from arrow_cc import (
    LR_PAIR,
    UD_PAIR,
    ArrowCcConfig,
    ArrowPair,
    arrow_rate_per_second,
    cc_value_changed,
    direction_for_vk,
    integrate_cc,
)
from keymap import (
    HIGH_ROW_VKS,
    LOW_ROW_VKS,
    VK_1,
    VK_2,
    midi_note,
    lower_octave_shift_vks_for,
    apply_bottom_rows_offset,
    offsets_for,
    parse_arm_chord_vk,
    upper_octave_shift_vks_for,
)
from overlay_model import (
    OverlaySnapshot,
    dual_midi_notes,
    f_dual_can_claim_after_owner_release,
    f_dual_can_open_after_f_key,
    f_dual_claim_allowed,
    f_dual_semitone_offsets,
)
from midi_out import MidiOut
from scale_fun_keys import (
    COLUMN_NUMBER_VKS,
    COLUMN_Q_VKS,
    scale_fun_degree_index,
    scale_fun_midi_at_index,
)
from space_cc_motion import space_cc_motion_triggered
from travel_curve import TravelCurve, cc127_from_raw_range, pitch_bend_from_raw_range
from strike_calibration import (
    MIN_CLUSTER_SAMPLES,
    MIN_SWEEP_SAMPLES,
    RepeatCluster,
    StrikeCalibKnot,
    StrikeCalibration,
    apply_calibration,
    bias_knots,
    build_knots_quantile_map,
    refine_knots_with_clusters,
    strike_signal,
    summarize_cluster,
)
from strike_estimators import StrikeFeatures
from strike_velocity import HallStrikeConfig
from velocity_sample import VelocityModel
from mouse_cc import (
    PITCH_CENTER,
    PITCH_MAX,
    apply_delta,
    cc_int,
    wheel_notches,
)

VK_BACK = 0x08
VK_SPACE = 0x20
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_F1 = 0x70
VK_F6 = 0x75
VK_F12 = 0x7B
VK_ESCAPE = 0x1B
VK_CAPITAL = 0x14
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_CONTROL = 0x11
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_DELETE = 0x2E
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_FN = 1033  # HallJoy virtual Fn (Attack Shark 3123)
VK_SCROLL = 0x91
VK_OEM_3 = 0xC0  # US `
VK_OEM_5 = 0xDC  # US \

_OVERLAY_HALL_VKS = frozenset({VK_SPACE, VK_DELETE, VK_PRIOR, VK_NEXT})

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MBUTTONDBLCLK = 0x0209
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_XBUTTONDBLCLK = 0x020D
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002

LLKHF_EXTENDED = 0x01
LLKHF_UP = 0x80
LLKHF_INJECTED = 0x10
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
HC_ACTION = 0

# Generic VK_SHIFT / VK_CONTROL / VK_MENU vs left/right codes.
_MODIFIER_LR = {
    VK_SHIFT: (VK_LSHIFT, VK_RSHIFT),
    VK_CONTROL: (VK_LCONTROL, VK_RCONTROL),
    VK_MENU: (VK_LMENU, VK_RMENU),
}
_OS_EXTENDED_VKS = frozenset({VK_RCONTROL, VK_RMENU, VK_RWIN})


def canonical_modifier_vk(vk: int, flags: int) -> int:
    """Map generic Shift/Ctrl/Alt to the left or right VK using the extended bit."""
    pair = _MODIFIER_LR.get(vk)
    if pair is None:
        return vk
    left, right = pair
    return right if flags & LLKHF_EXTENDED else left


def modifier_event_vks(
    vk: int,
    flags: int,
    is_up: bool,
    left_down: bool,
    right_down: bool,
) -> tuple[int, ...]:
    """Resolve a modifier event to left/right VKs.

    Windows sometimes delivers key-up as generic VK_SHIFT/VK_CONTROL with no
    matching left/right code. If we only listened for VK_LSHIFT, that up would
    never turn the key off.
    """
    pair = _MODIFIER_LR.get(vk)
    if pair is None:
        return (vk,)
    left, right = pair
    if flags & LLKHF_EXTENDED:
        # Left Alt often releases as SYSKEYUP VK_MENU|E0; not a physical RAlt key.
        if vk == VK_MENU and is_up and left_down and not right_down:
            return (left,)
        return (right,)
    if is_up:
        held = tuple(
            code for code, down in ((left, left_down), (right, right_down)) if down
        )
        if held:
            return held
    return (left,)


if sys.platform == "win32":
    LowLevelKeyboardProc = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
    )
    LowLevelMouseProc = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
    )
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.SetWindowsHookExW.argtypes = [
        ctypes.c_int,
        LowLevelKeyboardProc,
        wintypes.HINSTANCE,
        wintypes.DWORD,
    ]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK

    user32.CallNextHookEx.argtypes = [
        wintypes.HHOOK,
        ctypes.c_int,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t

    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL

    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short

    user32.GetKeyState.argtypes = [ctypes.c_int]
    user32.GetKeyState.restype = ctypes.c_short

    user32.GetKeyboardState.argtypes = [ctypes.c_void_p]
    user32.GetKeyboardState.restype = wintypes.BOOL

    user32.keybd_event.argtypes = [
        ctypes.c_ubyte,
        ctypes.c_ubyte,
        wintypes.DWORD,
        ctypes.c_size_t,
    ]
    user32.keybd_event.restype = None

    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.MapVirtualKeyW.restype = wintypes.UINT

    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
else:
    LowLevelKeyboardProc = None
    LowLevelMouseProc = None
    user32 = None
    kernel32 = None


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


@dataclass
class _AftertouchStroke:
    stroke_peak: int = 0
    press_ceiling: int = 0


@dataclass
class _HallCcBinding:
    vk: int
    cc_num: int
    channel: int | None
    curve: TravelCurve
    raw_min: int
    deadzone_raw: int = 0
    debug: bool = False
    down: bool = False
    last_value: int = -1
    stroke_peak: int = 0
    press_ceiling: int = 0
    invert: bool = False


@dataclass
class _HallPitchBinding:
    vk: int
    channel: int | None
    curve: TravelCurve
    raw_min: int
    deadzone_raw: int = 0
    semitones: float = 2.0
    direction: int = 1
    fixed_bend: bool = False
    debug: bool = False
    down: bool = False
    last_pitch: int = -1
    stroke_peak: int = 0
    press_ceiling: int = 0


class KeyboardController:
    def __init__(
        self,
        midi: MidiOut,
        root_note: int,
        velocities: dict[str, int],
        on_status: Callable[[str], None] | None = None,
        debug: bool = False,
        layout: str = "extended_janko",
        true_janko: bool = False,
        mouse_cc_y: int | None = 11,
        mouse_pitch_bend: bool = True,
        mouse_sensitivity: float = 0.4,
        mouse_pitch_sensitivity: float = 24.0,
        mouse_wheel_cc: int | None = 1,
        mouse_wheel_sensitivity: float = 8.0,
        mouse_wheel_pitch: bool = False,
        mouse_wheel_pitch_sensitivity: float = 512.0,
        mouse_wheel_pitch_snap_ms: int = 120,
        mouse_xbutton_low_rows: int = 5,
        mouse_xbutton_high_rows: int = 4,
        dual_channel: bool = False,
        channel_high_rows: int = 1,
        space_sustain_both: bool = True,
        hall_analog: Any | None = None,
        hall_effect: dict | None = None,
        aftertouch: dict | None = None,
        del_cc: dict | None = None,
        pgup_pitch: dict | None = None,
        pgdn_pitch: dict | None = None,
        f11_cc: dict | None = None,
        f12_cc: dict | None = None,
        scale_fun_keys: bool | None = None,
        nav_keys: dict | None = None,
        space_pedal: dict | None = None,
        lctrl_cc: dict | None = None,
        f11_pitch: dict | None = None,
        f12_pitch: dict | None = None,
        arrow_cc: dict | None = None,
        overlay_visible: bool = False,
        arm_chord_vk: object | None = None,
        start_armed: bool = True,
        bottom_rows_semitones: int = 2,
        scale_light: dict | None = None,
        gui_raw_keyboard: bool = False,
    ) -> None:
        if user32 is None:
            raise RuntimeError("Keyboard hook requires Windows. Run from Windows Python, not WSL.")
        self.midi = midi
        self.root_note = root_note
        self.layout = layout.strip().lower()
        self.true_janko = bool(true_janko)
        self.bottom_rows_semitones = int(bottom_rows_semitones)
        base_offsets = offsets_for(self.layout, true_janko=self.true_janko)
        self.offsets = apply_bottom_rows_offset(
            base_offsets,
            self.layout,
            self.bottom_rows_semitones,
        )
        self._upper_octave_shift_vks = upper_octave_shift_vks_for(self.layout)
        self._lower_octave_shift_vks = lower_octave_shift_vks_for(self.layout)
        self._velocity_model = VelocityModel.from_config(velocities)
        self._velocity_mode = self._velocity_model.mode
        he = dict(hall_effect or {})
        self._hall_enabled = bool(he.get("enabled", False))
        self._hall_log = bool(he.get("log", False)) or debug
        self._hall_log_last = 0.0
        self._hall_log_interval_s = max(0.02, float(he.get("log_interval_ms", 50)) / 1000.0)
        vel_block = he.get("velocity") if isinstance(he.get("velocity"), dict) else {}
        self._hall_vel_block = dict(vel_block)
        self._del_cc_cfg = dict(del_cc or {})
        self._pgup_pitch_cfg = dict(pgup_pitch or {})
        self._pgdn_pitch_cfg = dict(pgdn_pitch or {})
        self._travel_curve = TravelCurve.from_dict(vel_block)
        self._strike_curve = HallStrikeConfig.from_dict(vel_block, hall=he)
        strike_block = he.get("strike") if isinstance(he.get("strike"), dict) else {}
        calib_block = (
            strike_block.get("calibration")
            if isinstance(strike_block.get("calibration"), dict)
            else {}
        )
        self._strike_calibration = StrikeCalibration.from_dict(calib_block)
        self._calibration_capture: str | None = None
        self._calibration_sweep_active = False
        self._calibration_sweep_samples: list[float] = []
        self._calibration_sweep_bin_count = 7
        self._calibration_base_knots: list[StrikeCalibKnot] = list(
            self._strike_calibration.knots
        )
        self._calibration_cluster_active = False
        self._calibration_cluster_samples: list[float] = []
        self._calibration_clusters: list[RepeatCluster] = []
        self._config_ref: dict | None = None
        self._config_path: Any = None
        self._midi_port_name = ""
        self._overlay_always_on_top = False
        self._sharps_as_flats = False
        self._start_armed_pref = bool(start_armed)
        self._hall_analog = hall_analog
        self._hall_actuation_raw = max(1, int(he.get("actuation_raw", 120)))
        self._hall_release_raw = max(0, int(he.get("release_raw", 8)))
        if self._hall_release_raw >= self._hall_actuation_raw:
            self._hall_release_raw = max(0, self._hall_actuation_raw - 8)
        self._hall_rest_raw = max(0, int(he.get("rest_raw", 12)))
        self._hall_release_confirm_s = max(
            0.0, float(he.get("release_confirm_ms", 20)) / 1000.0
        )
        self._hall_release_below_since: dict[tuple[int, int], float] = {}
        self._hall_raw_note_on = bool(he.get("raw_note_on", True))
        self._hall_rearmed: set[tuple[int, int]] = set()
        at = dict(aftertouch or {})
        self._aftertouch_enabled = bool(at.get("enabled", True))
        self._aftertouch_min_change = max(1, int(at.get("min_change", 2)))
        at_raw_min = at.get("raw_min")
        self._aftertouch_raw_min = (
            self._hall_rest_raw
            if at_raw_min in (None, "null")
            else max(0, int(at_raw_min))
        )
        at_dz_raw = at.get("deadzone_raw")
        if at_dz_raw in (None, "null"):
            self._aftertouch_deadzone_raw = max(0, self._hall_rest_raw + 6)
        else:
            self._aftertouch_deadzone_raw = max(0, int(at_dz_raw))
        at_norm_dead = float(at.get("deadzone", 0.2))
        self._aftertouch_curve = TravelCurve.from_dict(
            {**vel_block, "deadzone": at_norm_dead}
        )
        if scale_fun_keys is None:
            self._scale_fun_keys = self.layout == "extended_janko"
        else:
            self._scale_fun_keys = bool(scale_fun_keys)
        sf_layout = self._scale_fun_keys
        self._hall_cc_bindings: list[_HallCcBinding] = []
        cc_rows: list[tuple[dict | None, int, int]] = [
            (del_cc, VK_DELETE, 11),
        ]
        # extended_janko: Left Ctrl is not a CC (octave/bend live on other keys).
        if self.layout != "extended_janko":
            cc_rows.append((lctrl_cc, VK_LCONTROL, 13))
        cc_rows.append((space_pedal, VK_SPACE, 64))
        if not sf_layout:
            cc_rows.append((f11_cc, VK_F1 + 10, 14))
            cc_rows.append((f12_cc, VK_F1 + 11, 15))
        for block, vk, default_cc in cc_rows:
            binding = self._hall_cc_binding_from_config(block, vk, default_cc, vel_block)
            if binding is not None:
                self._hall_cc_bindings.append(binding)
        sp_cfg = dict(space_pedal or {})
        self._space_invert = bool(sp_cfg.get("invert", False))
        self._space_sustain_off_cc = max(0, min(127, int(sp_cfg.get("sustain_off_cc", 0))))
        on_default = max(self._space_sustain_off_cc + 1, 1)
        self._space_sustain_on_cc = max(
            0, min(127, int(sp_cfg.get("sustain_on_cc", on_default)))
        )
        if self._space_sustain_on_cc <= self._space_sustain_off_cc:
            self._space_sustain_on_cc = min(127, self._space_sustain_off_cc + 1)
        self._space_cc_sustain_engaged = False
        self._space_chord_change_window_s = max(
            0.001, float(sp_cfg.get("chord_change_window_ms", 50)) / 1000.0
        )
        self._space_chord_change_min_delta = max(
            1, int(sp_cfg.get("chord_change_cc_delta", 14))
        )
        self._space_cc_samples: deque[tuple[float, int]] = deque(maxlen=256)
        self._space_pedal_enabled = bool(sp_cfg.get("enabled"))
        self._space_he_motion = (
            self._space_pedal_enabled
            and self._hall_cc_for_vk(VK_SPACE) is not None
        )
        self._hall_pitch_bindings: list[_HallPitchBinding] = []
        self._hall_pitch_poll_order: list[_HallPitchBinding] = []
        self._lwin_down = False
        self._rwin_down = False
        pitch_rows: list[tuple[dict | None, int, int, bool]] = [
            (pgdn_pitch, VK_NEXT, -1, bool(sf_layout)),
            (pgup_pitch, VK_PRIOR, 1, bool(sf_layout)),
        ]
        if self._hall_enabled and not sf_layout:
            pitch_rows.append((f11_pitch, VK_F1 + 10, -1, False))
            pitch_rows.append((f12_pitch, VK_F1 + 11, 1, False))
        for block, vk, default_dir, fixed in pitch_rows:
            binding = self._hall_pitch_binding_from_config(
                block, vk, vel_block, default_direction=default_dir, fixed_bend=fixed
            )
            if binding is not None:
                self._hall_pitch_bindings.append(binding)
                self._hall_pitch_poll_order.append(binding)
        nav_cfg = dict(nav_keys or {})
        self._nav_cc_default: dict[int, int] = {
            VK_DELETE: max(0, min(127, int(self._del_cc_cfg.get("cc", 11)))),
            VK_PRIOR: max(0, min(127, int(nav_cfg.get("page_up_cc", 12)))),
            VK_NEXT: max(0, min(127, int(nav_cfg.get("page_down_cc", 13)))),
        }
        self._nav_action: dict[int, str] = {
            VK_DELETE: self._coerce_nav_action(
                str(nav_cfg.get("delete", "expression")), VK_DELETE
            ),
            VK_PRIOR: self._coerce_nav_action(
                str(nav_cfg.get("page_up", "pitch_up")), VK_PRIOR
            ),
            VK_NEXT: self._coerce_nav_action(
                str(nav_cfg.get("page_down", "pitch_down")), VK_NEXT
            ),
        }
        self._nav_cc_by_vk: dict[int, _HallCcBinding] = {}
        self._nav_pitch_by_vk: dict[int, _HallPitchBinding] = {}
        for binding in self._hall_cc_bindings:
            if binding.vk in (VK_DELETE, VK_PRIOR, VK_NEXT):
                self._nav_cc_by_vk[binding.vk] = binding
        for binding in self._hall_pitch_bindings:
            if binding.vk in (VK_DELETE, VK_PRIOR, VK_NEXT):
                self._nav_pitch_by_vk[binding.vk] = binding
        self._reconcile_nav_bindings()
        self._last_aftertouch: dict[tuple[int, int], int] = {}
        self._aftertouch_stroke: dict[tuple[int, int], _AftertouchStroke] = {}
        self._aftertouch_key_order: dict[int, list[tuple[int, int]]] = {}
        self._last_channel_aftertouch: dict[int, int] = {}
        self.on_status = on_status or (lambda _msg: None)
        self.debug = debug
        self.mouse_cc_y = int(mouse_cc_y) if mouse_cc_y is not None else None
        self.mouse_pitch_bend = bool(mouse_pitch_bend)
        self.mouse_sensitivity = float(mouse_sensitivity)
        self.mouse_pitch_sensitivity = float(mouse_pitch_sensitivity)
        self.mouse_wheel_cc = int(mouse_wheel_cc) if mouse_wheel_cc is not None else None
        self.mouse_wheel_sensitivity = float(mouse_wheel_sensitivity)
        self.mouse_wheel_pitch = bool(mouse_wheel_pitch)
        self.mouse_wheel_pitch_sensitivity = float(mouse_wheel_pitch_sensitivity)
        self.mouse_wheel_pitch_snap_ms = max(0, int(mouse_wheel_pitch_snap_ms))
        self._cc_y = 0.0
        self._pitch = float(PITCH_CENTER)
        self._wheel_cc = 0.0
        self._last_cc_y = 0
        self._last_pitch = PITCH_CENTER
        self._last_wheel_cc = 0
        self._mmb = False
        self._wheel_snap_at: float | None = None

        self.enabled = bool(start_armed)
        self._gui_raw_keyboard = bool(gui_raw_keyboard)
        self._key_ingest_last: dict[tuple[int, bool], float] = {}
        self._high_row_octave_offset = 0
        self._lower_row_octave_offset = 0
        self._f_hold: dict[int, bool] = {vk: False for vk in range(VK_F1, VK_F12 + 1)}
        self._f1_sticky_mode = False
        self._lctrl = False
        self._rctrl = False
        self._left_arrow = False
        self._tgl_lctrl = False
        self._tgl_rctrl = False
        self._tgl_lshift = False
        self._tgl_rshift = False
        self._lalt = False
        self._ralt = False
        self._swallow_lalt = False
        self._swallow_ralt = False
        self._swallow_arm_vk_up = False
        self._arm_chord_vk = parse_arm_chord_vk(arm_chord_vk)
        self._held_notes: dict[tuple[int, int], int] = {}  # (device, vk) -> sounding midi
        self._space = False
        self._space_devices: set[int] = set()
        self._transpose = 0
        self._octave: dict[int, int] = {}
        self._pedal_low = False
        self._pedal_high = False
        self._sustained: dict[tuple[int, int], int] = {}
        self._held_dual_notes: dict[tuple[int, int], tuple[int, ...]] = {}
        self._sustained_dual: dict[tuple[int, int], tuple[int, ...]] = {}
        self._f_dual_owner: tuple[int, int] | None = None
        self._f_dual_can_claim = False
        self._space_sustain_engaged = False
        self._xbtn_low = int(mouse_xbutton_low_rows)
        self._xbtn_high = int(mouse_xbutton_high_rows)
        self.dual_channel = bool(dual_channel)
        if not 0 <= channel_high_rows <= 15:
            raise ValueError("channel_high_rows must be 0-15")
        self.channel_high_rows = int(channel_high_rows)
        self.space_sustain_both = bool(space_sustain_both)
        self._raw = None
        self._last_toggle = 0.0
        # RLock: _low_level holds this across _handle_key (F9/F10 call nudge_transpose).
        self._lock = threading.RLock()
        self.overlay_visible = bool(overlay_visible)
        self._overlay_down: set[int] = set()
        sl = dict(scale_light or {})
        self.scale_light_enabled = bool(sl.get("enabled", False))
        self._scale_mode = str(sl.get("mode", "ionian"))
        self._lock_tonic_position = bool(sl.get("lock_tonic_position", False))
        tonic_raw = sl.get("tonic", 0)
        if isinstance(tonic_raw, str):
            from scale_modes import parse_tonic

            self._scale_tonic_pc = parse_tonic(tonic_raw)
        else:
            self._scale_tonic_pc = int(tonic_raw) % 12
        self._scale_light_message = ""
        self._scale_light_worker = None
        self._arrow_cfg = ArrowCcConfig.from_dict(
            arrow_cc,
            hall_rest_raw=self._hall_rest_raw,
            vel_block=vel_block if isinstance(vel_block, dict) else {},
        )
        self._arrow_mode: Literal["transpose", "cc"] = "transpose"
        self._arrow_lr_pair = ArrowPair(LR_PAIR)
        self._arrow_ud_pair = ArrowPair(UD_PAIR)
        self._arrow_lr_value = float(self._arrow_cfg.initial_lr)
        self._arrow_ud_value = float(self._arrow_cfg.initial_ud)
        self._arrow_lr_sent = -1
        self._arrow_ud_sent = -1
        self._arrow_stroke: dict[int, _AftertouchStroke] = {}
        self._arrow_cc_last_poll = time.monotonic()

        self._hook = None
        self._mouse_hook = None
        self._proc = LowLevelKeyboardProc(self._low_level)
        self._mouse_proc = LowLevelMouseProc(self._low_level_mouse)
        self._installed = False

    def _scale_fun_keys_active(self) -> bool:
        return self.enabled and self._scale_fun_keys

    def on_mouse_delta(self, dx: int, dy: int) -> None:
        if not self.enabled:
            return
        if self.mouse_pitch_bend and dx:
            self._pitch = apply_delta(
                self._pitch,
                dx,
                self.mouse_pitch_sensitivity,
                lo=0.0,
                hi=float(PITCH_MAX),
            )
            if self._emit_pitch() and self.debug:
                self.on_status(f"  mouse LR    pitch={self._last_pitch}")
        if self.mouse_cc_y is not None and dy:
            self._cc_y = apply_delta(self._cc_y, -dy, self.mouse_sensitivity)
            up = cc_int(self._cc_y)
            if up != self._last_cc_y:
                self.midi.control_change(self.mouse_cc_y, up, self._lead_channel())
                self._last_cc_y = up
                if self.debug:
                    self.on_status(f"  mouse up    CC{self.mouse_cc_y}={up}")

    def on_mouse_wheel(self, wheel_delta: int) -> None:
        if not self.enabled:
            return
        notches = wheel_notches(wheel_delta)
        if self.mouse_wheel_pitch:
            self._pitch = apply_delta(
                self._pitch,
                notches,
                self.mouse_wheel_pitch_sensitivity,
                lo=0.0,
                hi=float(PITCH_MAX),
            )
            if self._emit_pitch() and self.debug:
                self.on_status(f"  wheel       pitch={self._last_pitch}")
            if self._mmb:
                self._wheel_snap_at = None
            else:
                self._wheel_snap_at = (
                    time.perf_counter() + self.mouse_wheel_pitch_snap_ms / 1000.0
                )
            return
        if self.mouse_wheel_cc is None:
            return
        self._wheel_cc = apply_delta(
            self._wheel_cc,
            notches,
            self.mouse_wheel_sensitivity,
        )
        value = cc_int(self._wheel_cc)
        if value != self._last_wheel_cc:
            self.midi.control_change(
                self.mouse_wheel_cc, value, self._lead_channel()
            )
            self._last_wheel_cc = value
            if self.debug:
                self.on_status(f"  wheel       CC{self.mouse_wheel_cc}={value}")

    def _emit_pitch(self) -> bool:
        pitch = cc_int(self._pitch, 0, PITCH_MAX)
        if pitch == self._last_pitch:
            return False
        self.midi.pitch_bend(pitch, self._lead_channel())
        self._last_pitch = pitch
        return True

    def _snap_pitch(self) -> None:
        self._wheel_snap_at = None
        self._pitch = float(PITCH_CENTER)
        if self._emit_pitch() and self.debug:
            self.on_status("  wheel       pitch=center")

    def wheel_snap_wait_ms(self) -> int | None:
        return self._wheel_snap_wait_ms()

    def hall_poll_wait_ms(self) -> int | None:
        """Wake the message loop often enough for raw note-on/off (no added sleep)."""
        if not self._hall_enabled:
            return None
        return 1

    def message_loop_wait_ms(self) -> int | None:
        snap = self._wheel_snap_wait_ms()
        hall = self.hall_poll_wait_ms()
        if hall is None:
            return snap
        if snap is None:
            return hall
        return min(snap, hall)

    def _wheel_snap_wait_ms(self) -> int | None:
        if self._wheel_snap_at is None:
            return None
        remaining = self._wheel_snap_at - time.perf_counter()
        if remaining <= 0:
            return 0
        return max(1, int(remaining * 1000.0))

    def poll_wheel_snap(self) -> None:
        if self._wheel_snap_at is None or self._mmb:
            return
        if time.perf_counter() < self._wheel_snap_at:
            return
        self._snap_pitch()

    def _hold_delta(self, left: bool, right: bool) -> int:
        return VelocityModel.hold_delta_from_modifiers(
            left, right, self._velocity_model.alt_hold
        )

    def _sample_hold_delta_for_vk(self, vk: int) -> int:
        if self._hall_enabled:
            return 0
        if self._lalt or self._ralt:
            return self._hold_delta(self._lalt, self._ralt)
        return 0

    def _hall_reader_ready(self) -> bool:
        return self._hall_analog is not None and self._hall_analog.ready

    def _arm_aftertouch_stroke(self, vk: int, key: tuple[int, int]) -> None:
        if not self._aftertouch_enabled or not self._hall_reader_ready():
            return
        _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            raw = self._aftertouch_raw_min
        stroke_peak = max(0, int(raw))
        scale = self._hall_analog.travel_scale_max()
        effective_floor = self._aftertouch_raw_min + self._aftertouch_deadzone_raw
        press_ceiling = max(scale, stroke_peak, effective_floor + 200)
        self._aftertouch_stroke[key] = _AftertouchStroke(
            stroke_peak=stroke_peak,
            press_ceiling=press_ceiling,
        )
        self._last_aftertouch.pop(key, None)

    def _aftertouch_pressure_from_raw(
        self, raw: int, stroke: _AftertouchStroke, scale: int
    ) -> int:
        raw_min = self._aftertouch_raw_min
        effective_floor = raw_min + self._aftertouch_deadzone_raw
        stroke.stroke_peak = max(stroke.stroke_peak, int(raw))
        if raw <= self._hall_release_raw or raw <= effective_floor:
            return 0
        raw_max = max(
            stroke.press_ceiling,
            stroke.stroke_peak,
            effective_floor + 1,
        )
        return cc127_from_raw_range(
            raw,
            raw_min,
            raw_max,
            self._aftertouch_curve,
            deadzone_raw=self._aftertouch_deadzone_raw,
        )

    def _aftertouch_register_note_on(self, vk: int, device: int) -> None:
        if not self._aftertouch_enabled:
            return
        ch = self._channel_for_vk(vk, device)
        key = (device, vk)
        order = self._aftertouch_key_order.setdefault(ch, [])
        if key in order:
            order.remove(key)
        order.append(key)

    def _aftertouch_note_released(self, vk: int, device: int) -> None:
        if not self._aftertouch_enabled:
            return
        ch = self._channel_for_vk(vk, device)
        key = (device, vk)
        order = self._aftertouch_key_order.get(ch, [])
        if key in order:
            order.remove(key)
        held = {
            k
            for k in self._held_notes
            if self._channel_for_vk(k[1], k[0]) == ch
        }
        if last_held_key_in_order(order, held) is None:
            last = self._last_channel_aftertouch.get(ch, -1)
            if last != 0:
                self.midi.channel_aftertouch(0, ch)
                self._last_channel_aftertouch[ch] = 0

    def _poll_channel_aftertouch(
        self, pressures: dict[tuple[int, int], int]
    ) -> None:
        seen: set[int] = set()
        for ch, order in list(self._aftertouch_key_order.items()):
            held = {
                k
                for k in self._held_notes
                if self._channel_for_vk(k[1], k[0]) == ch
            }
            last_key = last_held_key_in_order(order, held)
            if last_key is None:
                if ch not in seen:
                    last = self._last_channel_aftertouch.get(ch, -1)
                    if last != 0:
                        self.midi.channel_aftertouch(0, ch)
                        self._last_channel_aftertouch[ch] = 0
                    seen.add(ch)
                continue
            pressure = pressures.get(last_key)
            if pressure is None:
                continue
            if (
                abs(pressure - self._last_channel_aftertouch.get(ch, -1))
                >= self._aftertouch_min_change
            ):
                self.midi.channel_aftertouch(pressure, ch)
                self._last_channel_aftertouch[ch] = pressure
            seen.add(ch)

    def sample_velocity(self, vk: int) -> int:
        if self._hall_enabled and self._hall_reader_ready():
            features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
            return self._strike_midi_velocity(features)
        return self._velocity_model.sample(hold_delta=self._sample_hold_delta_for_vk(vk))

    def bind_config_storage(self, cfg: dict, config_path: Any) -> None:
        self._config_ref = cfg
        self._config_path = config_path
        self._midi_port_name = str(cfg.get("port", ""))
        self._start_armed_pref = bool(cfg.get("start_armed", True))
        ov = cfg.get("overlay")
        if isinstance(ov, dict):
            self._overlay_always_on_top = bool(ov.get("always_on_top", False))
            self._sharps_as_flats = bool(ov.get("sharps_as_flats", False))
            if "high_row_octave_offset" in ov:
                self._high_row_octave_offset = int(ov["high_row_octave_offset"])
            if "lower_row_octave_offset" in ov:
                self._lower_row_octave_offset = int(ov["lower_row_octave_offset"])

    def _persist_config(self) -> None:
        if self._config_ref is None or self._config_path is None:
            return
        try:
            from config_io import save_config
            from pathlib import Path

            save_config(Path(self._config_path), self._config_ref)
        except OSError:
            pass

    def _persist_scale_light(self) -> None:
        if self._config_ref is None:
            return
        from config_io import set_scale_light_config

        set_scale_light_config(
            self._config_ref,
            enabled=self.scale_light_enabled,
            mode=self._scale_mode,
            tonic_pc=self._scale_tonic_pc,
            lock_tonic_position=self._lock_tonic_position,
        )
        self._persist_config()

    def _persist_overlay_layout(self) -> None:
        if self._config_ref is None:
            return
        ov = self._config_ref.setdefault("overlay", {})
        ov["high_row_octave_offset"] = int(self._high_row_octave_offset)
        ov["lower_row_octave_offset"] = int(self._lower_row_octave_offset)
        self._persist_config()

    def _persist_nav_keys(self) -> None:
        if self._config_ref is None:
            return
        nav = self._config_ref.setdefault("nav_keys", {})
        nav["delete"] = str(self._nav_action.get(VK_DELETE, "off"))
        nav["page_up"] = str(self._nav_action.get(VK_PRIOR, "off"))
        nav["page_down"] = str(self._nav_action.get(VK_NEXT, "off"))
        for vk, key in (
            (VK_PRIOR, "page_up_cc"),
            (VK_NEXT, "page_down_cc"),
        ):
            binding = self._nav_cc_by_vk.get(vk)
            if binding is not None:
                nav[key] = int(binding.cc_num)
        del_b = self._nav_cc_by_vk.get(VK_DELETE)
        if del_b is not None:
            self._config_ref.setdefault("del_cc", {})["cc"] = int(del_b.cc_num)
        self._persist_config()

    def _strike_midi_velocity(self, features: StrikeFeatures) -> int:
        self._consume_calibration_capture(features)
        return apply_calibration(features, self._strike_calibration)

    def _consume_calibration_capture(self, features: StrikeFeatures) -> None:
        sig = strike_signal(features)
        which = self._calibration_capture
        unit = " raw/ms"
        if which == "soft":
            self._strike_calibration.signal_soft = sig
            self._strike_calibration.ready_hint = f"soft={sig:.2f}{unit}"
            self._calibration_capture = None
            self._sync_strike_calibration_two_knots()
            self._persist_strike_calibration()
        elif which == "hard":
            self._strike_calibration.signal_hard = sig
            self._strike_calibration.ready_hint = f"hard={sig:.2f}{unit}"
            self._calibration_capture = None
            self._sync_strike_calibration_two_knots()
            self._persist_strike_calibration()
        if self._calibration_sweep_active:
            self._calibration_sweep_samples.append(sig)
            if len(self._calibration_sweep_samples) > 256:
                self._calibration_sweep_samples.pop(0)
            n = len(self._calibration_sweep_samples)
            need = MIN_SWEEP_SAMPLES
            self._strike_calibration.ready_hint = (
                f"sweep {n}/{need}…" if n < need else f"sweep {n} — Finish when ready"
            )
        if self._calibration_cluster_active:
            self._calibration_cluster_samples.append(sig)
            if len(self._calibration_cluster_samples) > 64:
                self._calibration_cluster_samples.pop(0)
            n = len(self._calibration_cluster_samples)
            need = MIN_CLUSTER_SAMPLES
            self._strike_calibration.ready_hint = (
                f"cluster {n}/{need}…"
                if n < need
                else f"cluster {n} — Finish when ready"
            )

    def _sync_strike_calibration_two_knots(self) -> None:
        lo_s = float(self._strike_calibration.signal_soft)
        hi_s = float(self._strike_calibration.signal_hard)
        if hi_s <= lo_s + 1e-3:
            return
        midi_lo = min(self._strike_calibration.midi_soft, self._strike_calibration.midi_hard)
        midi_hi = max(self._strike_calibration.midi_soft, self._strike_calibration.midi_hard)
        self._strike_calibration.set_knots(
            [
                StrikeCalibKnot(signal=lo_s, midi=midi_lo),
                StrikeCalibKnot(signal=hi_s, midi=midi_hi),
            ]
        )

    def _persist_strike_calibration(self) -> None:
        if self._config_ref is None:
            return
        he = self._config_ref.setdefault("hall_effect", {})
        strike = he.setdefault("strike", {})
        strike["calibration"] = self._strike_calibration.to_dict()
        self._persist_config()

    def request_strike_calibration_capture(self, which: str) -> None:
        w = str(which).strip().lower()
        if w not in ("soft", "hard"):
            return
        self._calibration_capture = w
        self._strike_calibration.ready_hint = f"Play one {w} strike…"

    def set_strike_calibration_enabled(self, enabled: bool) -> None:
        self._strike_calibration.enabled = bool(enabled)
        self._persist_strike_calibration()

    def set_strike_calibration_midi(self, *, midi_soft: int, midi_hard: int) -> None:
        from velocity_sample import clamp_velocity

        self._strike_calibration.midi_soft = clamp_velocity(midi_soft)
        self._strike_calibration.midi_hard = clamp_velocity(midi_hard)
        if self._strike_calibration.ready() and len(self._strike_calibration.knots) == 2:
            self._sync_strike_calibration_two_knots()
        self._persist_strike_calibration()

    def start_strike_calibration_sweep(self, *, n_bins: int = 7) -> None:
        self._calibration_sweep_active = True
        self._calibration_cluster_active = False
        self._calibration_sweep_samples.clear()
        self._calibration_sweep_bin_count = max(2, min(15, int(n_bins)))
        self._calibration_capture = None
        self._strike_calibration.ready_hint = (
            f"Play freely soft→hard ({MIN_SWEEP_SAMPLES}+ notes)…"
        )

    def finish_strike_calibration_sweep(self) -> str:
        self._calibration_sweep_active = False
        midi_lo = int(self._strike_calibration.midi_soft)
        midi_hi = int(self._strike_calibration.midi_hard)
        result = build_knots_quantile_map(
            self._calibration_sweep_samples,
            midi_lo=midi_lo,
            midi_hi=midi_hi,
            n_knots=self._calibration_sweep_bin_count,
        )
        if result.knots:
            self._calibration_base_knots = list(result.knots)
            knots = result.knots
            if self._calibration_clusters:
                knots = refine_knots_with_clusters(
                    knots,
                    self._calibration_clusters,
                    midi_lo=midi_lo,
                    midi_hi=midi_hi,
                )
            self._strike_calibration.set_knots(knots)
            self._strike_calibration.enabled = True
            knot_note = f"{len(knots)} knots"
            warn = "; ".join(result.warnings) if result.warnings else ""
            hint = f"quantile OK: {knot_note}"
            if self._calibration_clusters:
                hint = f"{hint} + {len(self._calibration_clusters)} cluster(s)"
            if warn:
                hint = f"{hint} — {warn}"
            self._strike_calibration.ready_hint = hint
            self._persist_strike_calibration()
            return hint
        err = "; ".join(result.warnings) if result.warnings else "sweep failed"
        self._strike_calibration.ready_hint = err
        return err

    def start_strike_calibration_cluster(self) -> None:
        self._calibration_cluster_active = True
        self._calibration_sweep_active = False
        self._calibration_cluster_samples.clear()
        self._calibration_capture = None
        self._strike_calibration.ready_hint = (
            f"Repeat same dynamic ({MIN_CLUSTER_SAMPLES}+ notes)…"
        )

    def finish_strike_calibration_cluster(self) -> str:
        self._calibration_cluster_active = False
        if len(self._calibration_cluster_samples) < MIN_CLUSTER_SAMPLES:
            err = (
                f"Need at least {MIN_CLUSTER_SAMPLES} repeats "
                f"(have {len(self._calibration_cluster_samples)})"
            )
            self._strike_calibration.ready_hint = err
            return err
        cluster = summarize_cluster(self._calibration_cluster_samples)
        self._calibration_clusters.append(cluster)
        self._calibration_cluster_samples.clear()
        base = self._calibration_base_knots or list(self._strike_calibration.knots)
        if len(base) >= 2:
            midi_lo = int(self._strike_calibration.midi_soft)
            midi_hi = int(self._strike_calibration.midi_hard)
            refined = refine_knots_with_clusters(
                base,
                self._calibration_clusters,
                midi_lo=midi_lo,
                midi_hi=midi_hi,
            )
            self._strike_calibration.set_knots(refined)
            self._strike_calibration.enabled = True
            self._persist_strike_calibration()
        hint = (
            f"{len(self._calibration_clusters)} cluster(s): "
            f"μ={cluster.median:.1f}, σ={cluster.spread:.1f}"
        )
        self._strike_calibration.ready_hint = hint
        return hint

    def clear_strike_calibration_clusters(self) -> None:
        self._calibration_cluster_active = False
        self._calibration_cluster_samples.clear()
        self._calibration_clusters.clear()
        if len(self._calibration_base_knots) >= 2:
            self._strike_calibration.set_knots(self._calibration_base_knots)
            self._persist_strike_calibration()
        self._strike_calibration.ready_hint = "clusters cleared"

    def bias_strike_calibration(self, direction: str) -> None:
        if len(self._strike_calibration.knots) < 2:
            self._strike_calibration.ready_hint = "Run sweep first to bias curve"
            return
        d = str(direction).strip().lower()
        if d == "lighter":
            gamma = 0.85
        elif d == "stronger":
            gamma = 1.18
        else:
            return
        biased = bias_knots(self._strike_calibration.knots, gamma=gamma)
        self._calibration_base_knots = list(biased)
        self._strike_calibration.set_knots(biased)
        self._strike_calibration.ready_hint = f"biased {d}"
        self._persist_strike_calibration()

    def set_strike_calibration_knots(
        self, knots: Sequence[tuple[float, int]]
    ) -> None:
        from velocity_sample import clamp_velocity

        pts = sorted(
            (float(s), clamp_velocity(m)) for s, m in knots
        )
        if len(pts) < 2:
            return
        monotone: list[StrikeCalibKnot] = []
        for s, m in pts:
            if monotone:
                if s <= monotone[-1].signal + 1e-3:
                    s = monotone[-1].signal + 1e-3
                if m < monotone[-1].midi:
                    m = monotone[-1].midi
            monotone.append(StrikeCalibKnot(signal=s, midi=m))
        self._calibration_base_knots = list(monotone)
        self._strike_calibration.set_knots(monotone)
        self._strike_calibration.enabled = True
        self._strike_calibration.ready_hint = f"manual curve: {len(monotone)} knots"
        self._persist_strike_calibration()

    def cancel_strike_calibration_sweep(self) -> None:
        self._calibration_sweep_active = False
        self._calibration_sweep_samples.clear()
        self._strike_calibration.ready_hint = ""

    def strike_calibration_sweep_samples(self) -> tuple[float, ...]:
        return tuple(self._calibration_sweep_samples)

    def strike_calibration_sweep_active(self) -> bool:
        return bool(self._calibration_sweep_active)

    def set_hall_actuation_raw(self, raw: int) -> None:
        from dataclasses import replace

        raw = max(1, min(500, int(raw)))
        with self._lock:
            self._hall_actuation_raw = raw
            if self._hall_release_raw >= raw:
                self._hall_release_raw = max(0, raw - 8)
            curve = self._strike_curve.curve
            self._strike_curve = replace(
                self._strike_curve,
                curve=replace(curve, actuation_raw=raw),
            )
            if self._hall_analog is not None and hasattr(self._hall_analog, "_actuation_raw"):
                self._hall_analog._actuation_raw = raw  # noqa: SLF001
        if self._config_ref is not None:
            he = self._config_ref.setdefault("hall_effect", {})
            he["actuation_raw"] = raw
            self._persist_config()
        self._emit_status()

    def set_stroke_max_ms(self, ms: float) -> None:
        from dataclasses import replace

        ms_f = max(2.0, min(500.0, float(ms)))
        with self._lock:
            est = self._strike_curve.estimator
            self._strike_curve = replace(
                self._strike_curve, estimator=replace(est, stroke_max_ms=ms_f)
            )
        if self._config_ref is not None:
            strike = self._config_ref.setdefault("hall_effect", {}).setdefault("strike", {})
            strike["stroke_max_ms"] = int(round(ms_f))
            self._persist_config()

    def set_aftertouch_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._aftertouch_enabled = bool(enabled)
        if self._config_ref is not None:
            at = self._config_ref.setdefault("aftertouch", {})
            at["enabled"] = bool(enabled)
            self._persist_config()

    def set_aftertouch_deadzone(self, deadzone: float) -> None:
        dz = max(0.0, min(0.9, float(deadzone)))
        vel_block = dict(self._hall_vel_block)
        with self._lock:
            self._aftertouch_curve = TravelCurve.from_dict(
                {**vel_block, "deadzone": dz}
            )
        if self._config_ref is not None:
            at = self._config_ref.setdefault("aftertouch", {})
            at["deadzone"] = round(dz, 3)
            self._persist_config()

    def set_space_pedal_enabled(self, enabled: bool) -> None:
        en = bool(enabled)
        with self._lock:
            self._space_pedal_enabled = en
            self._space_he_motion = (
                en
                and self._hall_cc_for_vk(VK_SPACE) is not None
                and self._hall_enabled
            )
        if self._config_ref is not None:
            sp = self._config_ref.setdefault("space_pedal", {})
            sp["enabled"] = en
            self._persist_config()

    def set_space_pedal_invert(self, invert: bool) -> None:
        with self._lock:
            self._space_invert = bool(invert)
        if self._config_ref is not None:
            sp = self._config_ref.setdefault("space_pedal", {})
            sp["invert"] = bool(invert)
            self._persist_config()

    def _sync_midi_channel_list(self) -> None:
        chans = [int(self.midi.channel)]
        if self.dual_channel and self.channel_high_rows not in chans:
            chans.append(int(self.channel_high_rows))
        self.midi.channels = chans

    def set_midi_channel(self, channel: int) -> None:
        ch = max(0, min(15, int(channel)))
        with self._lock:
            self.midi.channel = ch
            self._sync_midi_channel_list()
        if self._config_ref is not None:
            self._config_ref["channel"] = ch
            self._persist_config()

    def set_dual_channel(self, enabled: bool) -> None:
        with self._lock:
            self.dual_channel = bool(enabled)
            self._sync_midi_channel_list()
        if self._config_ref is not None:
            self._config_ref["dual_channel"] = bool(enabled)
            self._persist_config()

    def set_channel_high_rows(self, channel: int) -> None:
        ch = max(0, min(15, int(channel)))
        with self._lock:
            self.channel_high_rows = ch
            self._sync_midi_channel_list()
        if self._config_ref is not None:
            self._config_ref["channel_high_rows"] = ch
            self._persist_config()

    def set_space_sustain_both(self, enabled: bool) -> None:
        with self._lock:
            self.space_sustain_both = bool(enabled)
        if self._config_ref is not None:
            self._config_ref["space_sustain_both"] = bool(enabled)
            self._persist_config()

    def set_midi_port_name(self, port_name: str) -> None:
        name = str(port_name).strip()
        if not name:
            return
        self._midi_port_name = name
        if self._config_ref is not None:
            self._config_ref["port"] = name
            self._persist_config()

    def set_overlay_always_on_top(self, enabled: bool) -> None:
        self._overlay_always_on_top = bool(enabled)
        if self._config_ref is not None:
            ov = self._config_ref.setdefault("overlay", {})
            ov["always_on_top"] = bool(enabled)
            self._persist_config()

    def set_sharps_as_flats(self, enabled: bool) -> None:
        self._sharps_as_flats = bool(enabled)
        if self._config_ref is not None:
            ov = self._config_ref.setdefault("overlay", {})
            ov["sharps_as_flats"] = self._sharps_as_flats
            self._persist_config()

    def set_start_armed_pref(self, enabled: bool) -> None:
        self._start_armed_pref = bool(enabled)
        if self._config_ref is not None:
            self._config_ref["start_armed"] = bool(enabled)
            self._persist_config()

    def settings_stroke_max_ms(self) -> float:
        return float(self._strike_curve.estimator.stroke_max_ms)

    def _hall_uses_raw_note_on(self) -> bool:
        return (
            self._hall_enabled
            and self._hall_raw_note_on
            and self._hall_reader_ready()
        )

    def poll_hall(self) -> None:
        if not self._hall_reader_ready():
            return
        if not self.enabled:
            if self._hall_log and self._hall_enabled:
                self._log_hall_samples()
            return
        raw_note_edges = self._hall_uses_raw_note_on()
        if raw_note_edges:
            self._poll_hall_cc()
            self._sync_space_sustain_latch()
            self._poll_hall_raw_notes()
            self._poll_hall_note_watchdog()
        if self._aftertouch_enabled:
            with self._lock:
                held = list(self._held_notes.items())
            scale = self._hall_analog.travel_scale_max()
            pressures: dict[tuple[int, int], int] = {}
            for key, note in held:
                device, vk = key
                _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
                if slot < 0:
                    continue
                stroke = self._aftertouch_stroke.get(key)
                if stroke is None:
                    self._arm_aftertouch_stroke(vk, key)
                    stroke = self._aftertouch_stroke.get(key)
                if stroke is None:
                    continue
                pressure = self._aftertouch_pressure_from_raw(raw, stroke, scale)
                pressures[key] = pressure
                last = self._last_aftertouch.get(key, -1)
                if abs(pressure - last) >= self._aftertouch_min_change:
                    self.midi.poly_aftertouch(
                        note, pressure, self._channel_for_vk(vk, device)
                    )
                    self._last_aftertouch[key] = pressure
            self._poll_channel_aftertouch(pressures)
        if not raw_note_edges:
            self._poll_hall_cc()
            self._sync_space_sustain_latch()
        self._poll_arrow_cc()
        self._poll_hall_pitch()
        if self._hall_log and self._hall_enabled:
            self._log_hall_samples()

    def _poll_hall_raw_notes(self, device: int = 0) -> None:
        for vk in self.offsets:
            self._hall_raw_note_edge(vk, device)

    def _poll_hall_note_watchdog(self, device: int = 0) -> None:
        """Turn off sounding notes when analog has been at or below release long enough."""
        if not self._hall_analog:
            return
        now = time.monotonic()
        confirm = self._hall_release_confirm_s
        for key in list(self._held_notes.keys()):
            dev, vk = key
            _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
            if slot < 0:
                continue
            if raw <= self._hall_release_raw:
                since = self._hall_release_below_since.get(key)
                if since is None:
                    self._hall_release_below_since[key] = now
                    since = now
                if confirm <= 0.0 or (now - since) >= confirm:
                    self._hall_release_below_since.pop(key, None)
                    self._release_note_key(vk, dev, raw=raw)
                    self._hall_rearmed.add(key)
            elif not self._key_switch_down_for_midi(vk):
                self._hall_release_below_since.pop(key, None)
                self._release_note_key(vk, dev, raw=raw)
                self._hall_rearmed.add(key)
            else:
                self._hall_release_below_since.pop(key, None)

    def _hall_raw_note_edge(self, vk: int, device: int) -> None:
        key = (device, vk)
        travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            return
        if raw <= self._hall_release_raw:
            self._hall_rearmed.add(key)
        if key in self._held_notes:
            return
        if key not in self._hall_rearmed:
            return
        if raw >= self._hall_actuation_raw:
            if not self._key_switch_down_for_midi(vk):
                self._hall_rearmed.add(key)
                return
            if key in self._sustained:
                self._held_notes[key] = self._sustained.pop(key)
                self._held_dual_notes[key] = self._sustained_dual.pop(key, ())
                self._repair_f_dual_on_sustain_reattack(vk, device)
                self._aftertouch_register_note_on(vk, device)
                return
            note = self._natural_note(vk, device)
            if note is None:
                return
            features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
            vel = self._strike_midi_velocity(features)
            self._hall_analog.set_key_pressed(vk, True)
            if self._hall_log:
                self.on_status(
                    f"  he raw-on vk=0x{vk:02x} raw={raw} dRaw={features.delta_raw:.0f}/"
                    f"{features.window_ms:.1f}ms spd={features.speed_raw_per_ms:.1f}/ms "
                    f"vel={vel}{features.log_suffix()}"
                )
            self.midi.note_on(note, vel, self._channel_for_vk(vk, device))
            self._held_notes[key] = note
            self._emit_dual_notes(vk, device, note, vel)
            self._arm_aftertouch_stroke(vk, key)
            self._aftertouch_register_note_on(vk, device)
            self._hall_rearmed.discard(key)
            if self.debug:
                self.on_status(
                    f"  note-on {note} vel={vel} held={list(self._held_notes.values())}"
                )

    def _release_note_key(self, vk: int, device: int, *, raw: int | None = None) -> None:
        key = (device, vk)
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        note = self._held_notes.pop(key, None)
        duals = self._held_dual_notes.pop(key, ())
        self._last_aftertouch.pop(key, None)
        self._aftertouch_stroke.pop(key, None)
        if note is not None:
            self._aftertouch_note_released(vk, device)
        if note is None:
            return
        if not self.dual_channel and self._pedal_for_vk(vk):
            self._sustained[key] = note
            if duals:
                self._sustained_dual[key] = duals
        else:
            self.midi.note_off(note, channel=self._channel_for_vk(vk, device))
            self._note_off_duals(vk, device, duals)
            if not self._sustain_active_for_vk(vk, device):
                self._release_f_dual_owner_slot(key)
        if self.debug:
            extra = f" raw={raw}" if raw is not None else ""
            self.on_status(f"  note-off {note}{extra}")

    def _log_hall_samples(self) -> None:
        now = time.perf_counter()
        if now - self._hall_log_last < self._hall_log_interval_s:
            return
        self._hall_log_last = now
        with self._lock:
            held_vks = [vk for (_, vk) in self._held_notes.keys()]
        held_set = set(held_vks)
        parts: list[str] = []
        for vk in held_vks[:8]:
            travel, raw, slot = self._hall_analog.read_travel_detail(vk)
            parts.append(f"0x{vk:02x}:s{slot} r={raw} t={travel:.2f}")
        for vk, raw, travel, motion_ms in self._hall_analog.motion_vks(8):
            if vk in held_set:
                continue
            parts.append(f"0x{vk:02x}:r={raw} t={travel:.2f} m={motion_ms:.0f}ms")
            if len(parts) >= 10:
                break
        if parts:
            self.on_status("  he " + " ".join(parts))

    def _top_modifier_down(self) -> tuple[bool, bool]:
        """Left Ctrl −2 oct and Left Alt −1 oct on top hand (key-down only)."""
        if not self.enabled:
            return False, False
        return self._lctrl, self._lalt

    def _f_upper_semitones(self) -> int:
        lctrl, lalt = self._top_modifier_down()
        semi = 0
        if lctrl:
            semi -= 24
        if lalt:
            semi -= 12
        return semi

    def _f_dual_semitone_offsets(self) -> list[int]:
        if not self.enabled:
            return []
        return f_dual_semitone_offsets(
            f1_hold=bool(self._f_hold.get(VK_F1, False)),
            f2_hold=bool(self._f_hold.get(VK_F1 + 1, False)),
            f1_sticky=self._f1_sticky_mode,
        )

    def _reset_f_dual_slot(self) -> None:
        self._f_dual_owner = None
        self._f_dual_can_claim = False

    def _sync_f_dual_after_f_key(self, *, is_up: bool) -> None:
        if is_up:
            self._f_dual_stop_layers()
        if self._f_dual_owner is not None:
            return
        self._f_dual_can_claim = f_dual_can_open_after_f_key(
            has_owner=False,
            offsets=self._f_dual_semitone_offsets(),
        )

    def _try_claim_f_dual(self, vk: int, device: int) -> bool:
        if not f_dual_claim_allowed(
            self._f_dual_can_claim,
            self._f_dual_owner is not None,
            vk in self._upper_octave_shift_vks,
            self._f_dual_semitone_offsets(),
        ):
            return False
        self._f_dual_owner = (device, vk)
        self._f_dual_can_claim = False
        return True

    def _reconcile_f_dual_owner_idle(self) -> None:
        """Clear ghost F-dual owner when key is gone and sustain no longer holds that row."""
        owner = self._f_dual_owner
        if owner is None:
            if not self._f_dual_can_claim and self._f_dual_semitone_offsets():
                self._f_dual_can_claim = f_dual_can_claim_after_owner_release(
                    self._f_dual_semitone_offsets()
                )
            return
        if owner in self._held_notes or owner in self._sustained:
            return
        vk, dev = owner[1], owner[0]
        if self._sustain_active_for_vk(vk, dev):
            return
        self._release_f_dual_owner_slot(owner)

    def _release_f_dual_owner_slot(self, key: tuple[int, int]) -> None:
        if key != self._f_dual_owner:
            return
        self._f_dual_owner = None
        self._f_dual_can_claim = f_dual_can_claim_after_owner_release(
            self._f_dual_semitone_offsets()
        )

    def _f_dual_owner_physically_held(self) -> bool:
        owner = self._f_dual_owner
        return owner is not None and owner in self._held_notes

    def _space_chord_change_motion(self) -> bool:
        if not self._space_he_motion or not self._hall_reader_ready():
            return False
        if not self._space_cc_samples:
            return False
        now = time.perf_counter()
        return space_cc_motion_triggered(
            self._space_cc_samples,
            now=now,
            window_s=self._space_chord_change_window_s,
            min_delta=self._space_chord_change_min_delta,
        )

    def _append_space_cc_sample(self, mapped_cc: int) -> None:
        if not self._space_he_motion:
            return
        now = time.perf_counter()
        self._space_cc_samples.append((now, mapped_cc))
        cutoff = now - self._space_chord_change_window_s
        while self._space_cc_samples and self._space_cc_samples[0][0] < cutoff:
            self._space_cc_samples.popleft()

    def _emit_dual_notes(self, vk: int, device: int, primary: int, vel: int) -> None:
        offsets = self._f_dual_semitone_offsets()
        if not offsets or vk not in self._upper_octave_shift_vks:
            return
        motion = self._space_chord_change_motion()
        if motion and self._f_dual_owner_physically_held():
            motion = False
        duals = dual_midi_notes(primary, offsets)
        if not duals:
            if not motion:
                self._release_f_dual_owner_slot((device, vk))
            return
        ch = self._channel_for_vk(vk, device)
        if motion:
            for n2 in duals:
                self.midi.note_on(n2, vel, ch)
            self._held_dual_notes[(device, vk)] = duals
            self._f_dual_owner = (device, vk)
            self._f_dual_can_claim = False
            return
        if not self._try_claim_f_dual(vk, device):
            return
        for n2 in duals:
            self.midi.note_on(n2, vel, ch)
        self._held_dual_notes[(device, vk)] = duals

    def _repair_f_dual_on_sustain_reattack(
        self, vk: int, device: int, *, vel: int = 80
    ) -> None:
        """Re-sound F1/F2 layers when the same key returns from sustain without dual state."""
        key = (device, vk)
        if self._f_dual_owner != key:
            return
        if self._held_dual_notes.get(key):
            return
        primary = self._held_notes.get(key)
        if primary is None:
            return
        offsets = self._f_dual_semitone_offsets()
        duals = dual_midi_notes(primary, offsets)
        if not duals:
            return
        ch = self._channel_for_vk(vk, device)
        for n2 in duals:
            self.midi.note_on(n2, vel, ch)
        self._held_dual_notes[key] = duals

    def _f_dual_stop_layers(self) -> None:
        if self._f_dual_owner is None:
            return
        key = self._f_dual_owner
        vk, dev = key[1], key[0]
        duals = self._held_dual_notes.pop(key, ())
        if not duals and key in self._sustained_dual:
            duals = self._sustained_dual.pop(key)
        self._note_off_duals(vk, dev, duals)

    def _note_off_duals(self, vk: int, device: int, duals: tuple[int, ...]) -> None:
        if not duals:
            return
        ch = self._channel_for_vk(vk, device)
        for n2 in duals:
            self.midi.note_off(n2, channel=ch)

    def _rctrl_zone_semitones(self) -> int:
        if not self.enabled:
            return 0
        return 12 if self._rctrl else 0

    def _left_arrow_semitones(self) -> int:
        if not self.enabled:
            return 0
        return 24 if self._left_arrow else 0

    def _hold_octave_upper(self) -> int:
        return self._high_row_octave_offset + self._f_upper_semitones()

    def _hold_octave_lower(self) -> int:
        shift = self._lower_row_octave_offset
        shift += self._rctrl_zone_semitones()
        shift += self._left_arrow_semitones()
        return shift

    def _row_hold_octave(self, vk: int) -> int:
        shift = 0
        if vk in self._upper_octave_shift_vks:
            shift += self._hold_octave_upper()
        if vk in self._lower_octave_shift_vks:
            shift += self._hold_octave_lower()
        return shift

    def _hold_octave_status(self) -> str:
        upper = self._hold_octave_upper()
        lower = self._hold_octave_lower()
        dual_labels: list[str] = []
        if self._f1_sticky_mode:
            dual_labels.append("F1sticky")
        if self._f_hold.get(VK_F1):
            dual_labels.append("F1-8ve")
        if self._f_hold.get(VK_F1 + 1):
            dual_labels.append("F2+8ve")
        if not upper and not lower and not dual_labels:
            return ""
        parts: list[str] = []
        if dual_labels:
            parts.append("dual=" + ",".join(dual_labels))
        if upper:
            labels: list[str] = []
            if self._high_row_octave_offset:
                labels.append(f"F3/F4={self._high_row_octave_offset:+d}")
            lctrl, lalt = self._top_modifier_down()
            if lctrl:
                labels.append("LCtrl")
            if lalt:
                labels.append("LAlt")
            detail = ",".join(labels)
            suffix = f" ({detail})" if detail else ""
            parts.append(f"top={upper:+d}{suffix}")
        if lower or self._lower_row_octave_offset:
            labels = []
            if self._lower_row_octave_offset:
                labels.append(f"F5/F6={self._lower_row_octave_offset:+d}")
            rctrl = self._rctrl_zone_semitones()
            if rctrl:
                labels.append(f"RCtrl{rctrl:+d}")
            if self._left_arrow:
                labels.append("Left+24")
            suffix = f" ({','.join(labels)})" if labels else ""
            parts.append(f"bottom={lower:+d}{suffix}")
        return " hold_oct " + " ".join(parts)

    def _velocity_status(self) -> str:
        m = self._velocity_model
        base = m.level
        alt = m.alt_hold
        alt_note = ""
        if self._lalt or self._ralt:
            d = self._hold_delta(self._lalt, self._ralt)
            alt_note = f" alt_mean={m.effective_mean(d)}"
        preset_note = ""
        if m.presets:
            preset_keys = "F7–F8" if self._hall_enabled else "F7–F12"
            preset_note = f" presets={m.presets} ({preset_keys})"
        if self._hall_enabled:
            he = " on" if self._hall_reader_ready() else " (starting…)"
            note_gate = f"note=raw>={self._hall_actuation_raw}"
            cal = ""
            if self._strike_calibration.enabled and self._strike_calibration.ready():
                c = self._strike_calibration
                cal = f" cal={c.midi_soft}-{c.midi_hard}"
            return f"velocity=strike_mean{cal} {note_gate}{he}"
        if m.mode == "fixed":
            return (
                f"velocity=fixed base={base}{alt_note}{preset_note} "
                f"(altΔ={alt.left}/{alt.right})"
            )
        h = m.humanize
        return (
            f"velocity=humanize base={base} sd={h.sd} corr={h.correlation}{alt_note}{preset_note} "
            f"(altΔ={alt.left}/{alt.right})"
        )

    def install(self) -> None:
        if user32 is None or kernel32 is None:
            raise RuntimeError("keyboard hook requires Windows")
        handle = kernel32.GetModuleHandleW(None)
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, handle, 0)
        if not self._hook:
            raise ctypes.WinError(ctypes.get_last_error())
        self._mouse_hook = user32.SetWindowsHookExW(
            WH_MOUSE_LL, self._mouse_proc, handle, 0
        )
        if not self._mouse_hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
            raise ctypes.WinError(ctypes.get_last_error())
        self._installed = True
        self._emit_status()

    def close(self) -> None:
        """Unhook, panic MIDI, and restore OS key/Caps state. Safe to call twice."""
        self.uninstall()

    def uninstall(self) -> None:
        # Unhook before taking _lock: the hook proc waits on that lock.
        extra_vks = self._extra_vks_no_caps(
            [vk for _dev, vk in self._held_notes]
            + [vk for _dev, vk in self._sustained]
        )
        self.enabled = False
        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
        self._installed = False
        with self._lock:
            self._silence()
            self._restore_os_keyboard(extra_vks=extra_vks)
            self._clear_modifier_tracking()

    def _emit_status(self) -> None:
        state = "ON" if self.enabled else "OFF"
        self.on_status(
            f"[{state}] layout={self.layout} {self._velocity_status()}"
            f" cc{self.mouse_cc_y}={self._last_cc_y} pitch={self._last_pitch}"
            f" wheel_cc={self.mouse_wheel_cc}={self._last_wheel_cc if self.mouse_wheel_cc is not None else 'off'}"
            f" transpose={self._transpose}"
            f"{self._octave_status()}{self._hold_octave_status()}"
            f" arrows={self._arrow_mode}"
            f"{self._arrow_cc_status()}"
            f" pedalL={'on' if self._pedal_low else 'off'}"
            f" pedalH={'on' if self._pedal_high else 'off'}"
        )

    def _silence(self) -> None:
        had_space = self._space
        had_low = self._pedal_low
        had_high = self._pedal_high
        self._space = False
        self._space_devices.clear()
        self._pedal_low = False
        self._pedal_high = False
        try:
            if self.dual_channel:
                if had_space or had_low:
                    self.midi.sustain(False, self.midi.channel)
                if had_high or (self.space_sustain_both and had_space):
                    self.midi.sustain(False, self.channel_high_rows)
            elif had_space:
                self.midi.sustain(False, self._space_sustain_channel())
        except RuntimeError:
            pass
        for key, note in list(self._sustained.items()):
            try:
                self.midi.note_off(note, channel=self._channel_for_vk(key[1], key[0]))
            except RuntimeError:
                pass
        self._sustained.clear()
        self._sustained_dual.clear()
        self._held_notes.clear()
        self._held_dual_notes.clear()
        self._reset_f_dual_slot()
        self._last_aftertouch.clear()
        self._aftertouch_stroke.clear()
        self._aftertouch_key_order.clear()
        self._last_channel_aftertouch.clear()
        self._hall_rearmed.clear()
        self._hall_release_below_since.clear()
        self._lwin_down = False
        self._rwin_down = False
        self._clear_arrow_key_state()
        self._mmb = False
        self._wheel_snap_at = None
        self._pitch = float(PITCH_CENTER)
        self._last_pitch = PITCH_CENTER
        for binding in self._hall_cc_bindings:
            if binding.down or binding.last_value > 0:
                binding.down = False
                binding.stroke_peak = 0
                binding.press_ceiling = 0
                binding.last_value = -1
                try:
                    self._send_hall_cc_value(binding, 0)
                except RuntimeError:
                    pass
        for binding in self._hall_pitch_bindings:
            if binding.down or binding.last_pitch != PITCH_CENTER:
                binding.down = False
                binding.stroke_peak = 0
                binding.press_ceiling = 0
                try:
                    self._send_hall_pitch_center(binding)
                except RuntimeError:
                    pass
                binding.last_pitch = -1
        try:
            self.midi.panic()
        except RuntimeError:
            pass

    def set_raw_input(self, raw) -> None:
        self._raw = raw

    def _os_key_event(self, vk: int, *, up: bool) -> None:
        if user32 is None or vk > 0xFF:
            return
        scan = int(user32.MapVirtualKeyW(vk, 0)) & 0xFF
        flags = KEYEVENTF_KEYUP if up else 0
        if vk in _OS_EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        user32.keybd_event(vk, scan, flags, 0)

    def _flush_modifiers_to_os(self) -> None:
        """Release OS modifier state after swallowing the arm chord or notes.

        Injected key-ups are ignored by the hook (LLKHF_INJECTED), so
        `_tgl_*` still follows the physical keys for the next arm chord.
        """
        for vk in (
            VK_LCONTROL,
            VK_RCONTROL,
            VK_CONTROL,
            VK_LSHIFT,
            VK_RSHIFT,
            VK_SHIFT,
            VK_LMENU,
            VK_RMENU,
            VK_MENU,
            VK_LWIN,
            VK_RWIN,
        ):
            self._os_key_event(vk, up=True)
        self._lctrl = False
        self._rctrl = False
        self._left_arrow = False

    def _clear_modifier_tracking(self) -> None:
        self._tgl_lctrl = False
        self._tgl_rctrl = False
        self._tgl_lshift = False
        self._tgl_rshift = False
        self._lalt = False
        self._ralt = False
        self._lwin_down = False
        self._rwin_down = False
        self._lctrl = False
        self._rctrl = False
        self._left_arrow = False
        self._swallow_arm_vk_up = False
        self._overlay_down.clear()

    @staticmethod
    def _extra_vks_no_caps(extra_vks: list[int] | None) -> list[int]:
        if not extra_vks:
            return []
        return [vk for vk in extra_vks if vk != VK_CAPITAL]

    def _restore_os_keyboard(self, extra_vks: list[int] | None = None) -> None:
        """Unstick keys the hook swallowed.

        Never synthesize VK_CAPITAL key-ups: while armed the hook swallows Caps
        for MIDI, so the OS often never saw a down — an injected up desyncs Caps
        Lock until reboot.
        """
        vks: list[int] = []
        if extra_vks:
            vks.extend(self._extra_vks_no_caps(extra_vks))
        vks.extend(self.offsets)
        vks.extend(range(VK_F1, VK_F12 + 1))
        vks.extend(
            (
                VK_LCONTROL,
                VK_RCONTROL,
                VK_CONTROL,
                VK_LSHIFT,
                VK_RSHIFT,
                VK_SHIFT,
                VK_LMENU,
                VK_RMENU,
                VK_MENU,
                VK_LWIN,
                VK_RWIN,
                VK_SPACE,
                VK_TAB,
                VK_RETURN,
                VK_BACK,
                VK_ESCAPE,
                VK_DELETE,
                VK_PRIOR,
                VK_NEXT,
                VK_LEFT,
                VK_RIGHT,
                VK_UP,
                VK_DOWN,
            )
        )
        seen: set[int] = set()
        for vk in vks:
            if vk == VK_CAPITAL:
                continue
            if vk in seen:
                continue
            seen.add(vk)
            self._os_key_event(vk, up=True)
        self._flush_modifiers_to_os()

    def _toggle(self) -> None:
        now = time.perf_counter()
        if now - self._last_toggle < 0.15:
            return
        self._last_toggle = now
        extra_vks = self._extra_vks_no_caps(
            [vk for _dev, vk in self._held_notes]
            + [vk for _dev, vk in self._sustained]
        )
        self.enabled = not self.enabled
        # Ctrl+Shift were delivered to the OS before the arm key armed us; Shift is then
        # a note whose key-up is swallowed, which leaves OS Shift stuck down.
        self._flush_modifiers_to_os()
        self._tgl_lctrl = False
        self._tgl_rctrl = False
        self._tgl_lshift = False
        self._tgl_rshift = False
        if not self.enabled:
            self._high_row_octave_offset = 0
            self._lower_row_octave_offset = 0
            for vk in self._f_hold:
                self._f_hold[vk] = False
            self._f1_sticky_mode = False
            self._silence()
            self._restore_os_keyboard(extra_vks=extra_vks)
        self._emit_status()

    def _is_left_alt(self, vk: int, flags: int) -> bool:
        if vk not in (VK_MENU, VK_LMENU, VK_RMENU):
            return False
        return canonical_modifier_vk(vk, flags) == VK_LMENU

    def _is_right_alt(self, vk: int, flags: int) -> bool:
        if vk not in (VK_MENU, VK_LMENU, VK_RMENU):
            return False
        return canonical_modifier_vk(vk, flags) == VK_RMENU

    def _any_alt(self) -> bool:
        return self._lalt or self._ralt

    def _octave_status(self) -> str:
        octs = self._octave.get(0, 0)
        if not octs:
            return ""
        return f" oct={octs // 12:+d}"

    def _natural_note(self, vk: int, device: int = 0) -> int | None:
        return midi_note(
            vk,
            self.root_note,
            self.offsets,
            self._transpose + self._octave.get(device, 0) + self._row_hold_octave(vk),
        )

    def _track_lr_pair(
        self,
        vk: int,
        flags: int,
        is_up: bool,
        *,
        generic: int,
        left_vk: int,
        right_vk: int,
        left_attr: str,
        right_attr: str,
    ) -> None:
        if vk not in (generic, left_vk, right_vk):
            return
        left_down = getattr(self, left_attr)
        right_down = getattr(self, right_attr)
        for mapped in modifier_event_vks(vk, flags, is_up, left_down, right_down):
            if mapped == left_vk:
                setattr(self, left_attr, not is_up)
            elif mapped == right_vk:
                setattr(self, right_attr, not is_up)

    def _track_toggle_modifiers(self, vk: int, flags: int, is_up: bool) -> None:
        """Hook-visible Ctrl/Shift state for the arm chord (not GetAsyncKeyState)."""
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_CONTROL,
            left_vk=VK_LCONTROL,
            right_vk=VK_RCONTROL,
            left_attr="_tgl_lctrl",
            right_attr="_tgl_rctrl",
        )
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_SHIFT,
            left_vk=VK_LSHIFT,
            right_vk=VK_RSHIFT,
            left_attr="_tgl_lshift",
            right_attr="_tgl_rshift",
        )

    def _ctrl_physically_down(self) -> bool:
        if user32 is None:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_LCONTROL) & 0x8000
            or user32.GetAsyncKeyState(VK_RCONTROL) & 0x8000
        )

    def _shift_physically_down(self) -> bool:
        if user32 is None:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_LSHIFT) & 0x8000
            or user32.GetAsyncKeyState(VK_RSHIFT) & 0x8000
        )

    def _vk_physically_down(self, vk: int) -> bool:
        if user32 is None:
            return False
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def _hook_tracks_key_down(self, vk: int) -> bool:
        """LL hook key-down state; reliable when GetAsyncKeyState lies under swallow."""
        return vk in self._overlay_down

    def _key_switch_down_for_midi(self, vk: int) -> bool:
        return self._vk_physically_down(vk) or self._hook_tracks_key_down(vk)

    def _modifier_keys_down_sync(self) -> tuple[bool, bool]:
        """Sync modifier snapshot (fallback when _tgl_* missed before arm key)."""
        if user32 is None:
            return False, False
        ctrl = bool(
            user32.GetKeyState(VK_LCONTROL) & 0x8000
            or user32.GetKeyState(VK_RCONTROL) & 0x8000
            or user32.GetKeyState(VK_CONTROL) & 0x8000
        )
        shift = bool(
            user32.GetKeyState(VK_LSHIFT) & 0x8000
            or user32.GetKeyState(VK_RSHIFT) & 0x8000
            or user32.GetKeyState(VK_SHIFT) & 0x8000
        )
        return ctrl, shift

    def _modifier_keys_down_keyboard_state(self) -> tuple[bool, bool]:
        """256-key snapshot; works when hook missed modifier downs before the arm key."""
        if user32 is None:
            return False, False
        state = (ctypes.c_ubyte * 256)()
        if not user32.GetKeyboardState(state):
            return False, False

        def down(vk: int) -> bool:
            return bool(state[vk & 0xFF] & 0x80)

        ctrl = down(VK_LCONTROL) or down(VK_RCONTROL) or down(VK_CONTROL)
        shift = down(VK_LSHIFT) or down(VK_RSHIFT) or down(VK_SHIFT)
        return ctrl, shift

    def _toggle_chord_modifiers_down(self) -> bool:
        tracked = (self._tgl_lctrl or self._tgl_rctrl) and (
            self._tgl_lshift or self._tgl_rshift
        )
        if tracked:
            return True
        # Tk GUI in this process can leave _tgl_* stale on the first chord after focus;
        # GetKeyState at arm-key time matches physical Ctrl+Shift (not GetAsyncKeyState).
        ctrl, shift = self._modifier_keys_down_sync()
        if ctrl and shift:
            return True
        ctrl, shift = self._modifier_keys_down_keyboard_state()
        return ctrl and shift

    def _handle_arm_chord_key(
        self, vk: int, flags: int, is_up: bool, device: int
    ) -> bool | None:
        """Arm/disarm on Ctrl+Shift+``arm_chord_vk`` (default A). None if not arm key."""
        if vk != self._arm_chord_vk:
            return None
        if is_up:
            if self._swallow_arm_vk_up:
                self._swallow_arm_vk_up = False
                return True
            if self.enabled and vk in self.offsets:
                return self._handle_mapped_note(vk, True, device)
            return False
        if self._toggle_chord_modifiers_down():
            self._toggle()
            self._swallow_arm_vk_up = True
            return True
        if self.enabled and vk in self.offsets:
            return self._handle_mapped_note(vk, False, device)
        return False

    def _is_left_ctrl(self, vk: int, flags: int) -> bool:
        if vk not in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
            return False
        return canonical_modifier_vk(vk, flags) == VK_LCONTROL

    def _is_right_ctrl(self, vk: int, flags: int) -> bool:
        if vk not in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
            return False
        return canonical_modifier_vk(vk, flags) == VK_RCONTROL

    def _device_channels(self, _device: int) -> tuple[int, int]:
        return (self.midi.channel, self.channel_high_rows)

    def _channel_for_vk(self, vk: int, device: int = 0) -> int:
        chord, high = self._device_channels(device)
        if self.dual_channel and vk in HIGH_ROW_VKS:
            return high
        return chord

    def _lead_channel(self) -> int:
        if self.dual_channel:
            return self.channel_high_rows
        return self.midi.channel

    def _space_sustain_channel(self) -> int | None:
        if self.dual_channel:
            return self.midi.channel
        return None

    def _update_space_cc_sustain_state(self, mapped_cc: int) -> None:
        if mapped_cc <= self._space_sustain_off_cc:
            self._space_cc_sustain_engaged = False
        elif mapped_cc >= self._space_sustain_on_cc:
            self._space_cc_sustain_engaged = True

    def _hall_space_pedal_engaged(self) -> bool:
        if not self._hall_reader_ready():
            return False
        binding = self._hall_cc_for_vk(VK_SPACE)
        if binding is None:
            return False
        if binding.down and binding.last_value < 0:
            return True
        return self._space_cc_sustain_engaged

    def _space_midi_sustain_active(self) -> bool:
        key_down = (
            self._space
            or bool(self._space_devices)
            or self._hall_space_pedal_engaged()
        )
        if self._space_invert:
            return not key_down
        return key_down

    def _space_on_channel(self, ch: int) -> bool:
        if not self._space_midi_sustain_active():
            return False
        if self._hall_space_pedal_engaged():
            binding = self._hall_cc_for_vk(VK_SPACE)
            sp_ch = self.midi.channel
            if binding is not None and binding.channel is not None:
                sp_ch = binding.channel
            elif self.dual_channel:
                sp_ch = self.channel_high_rows
            if self.dual_channel and self.space_sustain_both:
                if ch in (self.midi.channel, self.channel_high_rows):
                    return True
            if ch == sp_ch:
                return True
        if self._space and (
            ch == self.midi.channel
            or (self.space_sustain_both and ch == self.channel_high_rows)
        ):
            return True
        for dev in self._space_devices:
            chord, high = self._device_channels(dev)
            if chord == ch or (self.space_sustain_both and high == ch):
                return True
        if self._space_invert and not self._space and not self._space_devices:
            if ch == self.midi.channel:
                return True
            if self.space_sustain_both and ch == self.channel_high_rows:
                return True
        return False

    def _emit_chord_sustain(self) -> None:
        self.midi.sustain(
            self._space_on_channel(self.midi.channel) or self._pedal_low,
            self.midi.channel,
        )

    def _emit_space_sustain(self) -> None:
        self._emit_chord_sustain()
        if self.space_sustain_both:
            self._emit_lead_sustain()

    def _emit_lead_sustain(self) -> None:
        down = self._pedal_high or self._space_on_channel(self.channel_high_rows)
        self.midi.sustain(down, self.channel_high_rows)

    def _pedal_for_vk(self, vk: int) -> bool:
        if vk in LOW_ROW_VKS:
            return self._pedal_low
        if vk in HIGH_ROW_VKS:
            return self._pedal_high
        return False

    def _sustain_active_for_vk(self, vk: int, device: int = 0) -> bool:
        """Whether sustain CC (or split pedal) would keep this key's channel ringing."""
        if not self.dual_channel:
            if vk in LOW_ROW_VKS and self._pedal_low:
                return True
            if vk in HIGH_ROW_VKS and self._pedal_high:
                return True
            return self._space_on_channel(self._channel_for_vk(vk, device))
        if vk in LOW_ROW_VKS:
            return self._pedal_low or self._space_on_channel(self.midi.channel)
        if vk in HIGH_ROW_VKS:
            return (
                self._pedal_high
                or self._space_on_channel(self.channel_high_rows)
            )
        return self._space_on_channel(self._channel_for_vk(vk, device))

    def _release_f_dual_owner_after_sustain(self, low: bool | None) -> None:
        """Reopen F1/F2 slot when the owner's note is no longer sustain-held."""
        owner = self._f_dual_owner
        if owner is None:
            return
        if owner in self._held_notes or owner in self._sustained:
            return
        vk, dev = owner[1], owner[0]
        if low is not None:
            band = LOW_ROW_VKS if low else HIGH_ROW_VKS
            if vk not in band:
                return
        if self._sustain_active_for_vk(vk, dev):
            return
        self._release_f_dual_owner_slot(owner)

    def _flush_sustained_without_active_pedal(self, *, low: bool | None = None) -> None:
        """Note-off sustained keys once no pedal still holds them (incl. HE Space CC 0)."""
        for key in list(self._sustained):
            vk, dev = key[1], key[0]
            if low is not None:
                band = LOW_ROW_VKS if low else HIGH_ROW_VKS
                if vk not in band:
                    continue
            if key in self._held_notes:
                self._sustained.pop(key, None)
                self._sustained_dual.pop(key, None)
                continue
            if self._sustain_active_for_vk(vk, dev):
                continue
            note = self._sustained.pop(key)
            duals = self._sustained_dual.pop(key, ())
            self.midi.note_off(note, channel=self._channel_for_vk(vk, dev))
            self._note_off_duals(vk, dev, duals)
            self._release_f_dual_owner_slot(key)

    def _sync_space_sustain_latch(self) -> None:
        """On sustain disengage, flush ghost _sustained (F-dual slot separate)."""
        engaged = self._space_midi_sustain_active()
        if self._space_sustain_engaged and not engaged:
            self._flush_sustained_without_active_pedal()
            self._reconcile_f_dual_owner_idle()
        self._space_sustain_engaged = engaged

    def _release_sustained(self, low: bool) -> None:
        band = LOW_ROW_VKS if low else HIGH_ROW_VKS
        for key in [k for k in self._sustained if k[1] in band]:
            if key in self._held_notes:
                self._sustained.pop(key, None)
                self._sustained_dual.pop(key, None)
                continue
            note = self._sustained.pop(key)
            duals = self._sustained_dual.pop(key, ())
            self.midi.note_off(note, channel=self._channel_for_vk(key[1], key[0]))
            self._note_off_duals(key[1], key[0], duals)
            self._release_f_dual_owner_slot(key)

    def _set_pedal(self, low: bool, down: bool) -> None:
        if low:
            if self._pedal_low == down:
                return
            self._pedal_low = down
            if self.dual_channel:
                self._emit_chord_sustain()
                if not down:
                    self._flush_sustained_without_active_pedal(low=True)
                    self._reconcile_f_dual_owner_idle()
            elif not down:
                self._release_sustained(True)
        else:
            if self._pedal_high == down:
                return
            self._pedal_high = down
            if self.dual_channel:
                self._emit_lead_sustain()
                if not down:
                    self._flush_sustained_without_active_pedal(low=False)
                    self._reconcile_f_dual_owner_idle()
            elif not down:
                self._release_sustained(False)
        if self.debug:
            which = "low-rows" if low else "high-rows"
            self.on_status(f"  split-sustain {which}={'on' if down else 'off'}")

    def _handle_mmb(self, down: bool) -> bool:
        if not self.enabled or not self.mouse_wheel_pitch:
            return False
        if down:
            self._mmb = True
            self._wheel_snap_at = None
        elif self._mmb:
            self._mmb = False
            self._snap_pitch()
        return True

    def _low_level_mouse(self, nCode: int, wParam: int, lParam: int) -> int:
        try:
            if nCode >= HC_ACTION and wParam in (
                WM_MBUTTONDOWN,
                WM_MBUTTONUP,
                WM_MBUTTONDBLCLK,
            ):
                if self._handle_mmb(wParam != WM_MBUTTONUP):
                    return 1
            if nCode >= HC_ACTION and wParam in (
                WM_XBUTTONDOWN,
                WM_XBUTTONUP,
                WM_XBUTTONDBLCLK,
            ):
                info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                xbtn = (int(info.mouseData) >> 16) & 0xFFFF
                which = 4 if xbtn == XBUTTON1 else 5 if xbtn == XBUTTON2 else 0
                if which and self.enabled:
                    down = wParam != WM_XBUTTONUP
                    if which == self._xbtn_low:
                        self._set_pedal(True, down)
                    elif which == self._xbtn_high:
                        self._set_pedal(False, down)
                    return 1
        except Exception as exc:  # noqa: BLE001
            try:
                self.on_status(f"mouse hook error: {exc}")
            except Exception:
                pass
        return user32.CallNextHookEx(self._mouse_hook, nCode, wParam, lParam)

    def _low_level(self, nCode: int, wParam: int, lParam: int) -> int:
        try:
            if nCode < HC_ACTION:
                return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)
            info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            vk = int(info.vkCode)
            flags = int(info.flags)
            is_up = bool(flags & LLKHF_UP) or wParam in (WM_KEYUP, WM_SYSKEYUP)
            if bool(flags & LLKHF_INJECTED):
                return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)
            with self._lock:
                eat = self._ingest_key(vk, flags, is_up, 0)
                if self.debug and (eat or (self.enabled and vk in self.offsets)):
                    self.on_status(
                        f"  ll vk={vk:#x} up={is_up} eat={int(bool(eat))}"
                    )
            if eat:
                return 1
        except Exception as exc:  # noqa: BLE001 — never throw out of a hook
            try:
                self.on_status(f"hook error: {exc}")
            except Exception:
                pass
        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

    def on_raw_key(self, device: int, vk: int, is_up: bool, ext_flags: int) -> None:
        if not self._gui_raw_keyboard:
            return
        flags = int(ext_flags)
        if is_up:
            flags |= LLKHF_UP
        with self._lock:
            if self.debug:
                self.on_status(f"  raw vk={vk:#x} up={is_up} dev={device}")
            self._ingest_key(vk, flags, is_up, device)

    def _shift_held_for_event(self, device: int) -> tuple[bool, bool]:
        return (
            self._tgl_lshift or (device, VK_LSHIFT) in self._held_notes,
            self._tgl_rshift or (device, VK_RSHIFT) in self._held_notes,
        )

    def _handle_mapped_note(self, vk: int, is_up: bool, device: int) -> bool:
        if self._hall_uses_raw_note_on():
            if is_up:
                self._hall_note_off_from_hook(vk, device)
            return True
        return self._handle_note(vk, is_up, device)

    def _hall_note_off_from_hook(self, vk: int, device: int) -> None:
        """Backup note-off if analog release was missed (hook key-up)."""
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        key = (device, vk)
        if key not in self._held_notes:
            return
        raw = 0
        slot = -1
        if self._hall_analog is not None:
            _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot >= 0 and raw > self._hall_actuation_raw and (
            self._vk_physically_down(vk) or self._hook_tracks_key_down(vk)
        ):
            return
        self._release_note_key(vk, device, raw=raw)
        self._hall_rearmed.add(key)

    def set_overlay_visible(self, visible: bool) -> None:
        """UI thread only. Flips the flag; does not touch tk from this side."""
        with self._lock:
            self.overlay_visible = bool(visible)

    def bind_scale_light_worker(self, worker: Any) -> None:
        self._scale_light_worker = worker

    def keyboard_rgb_supported(self) -> bool:
        worker = self._scale_light_worker
        return bool(worker is not None and worker.is_compatible())

    def request_scale_light_refresh(self, *, force: bool = False) -> None:
        worker = self._scale_light_worker
        if worker is not None:
            worker.request_refresh(force=force)

    def upload_keyboard_rgb(self) -> None:
        self.request_scale_light_refresh(force=True)

    def set_scale_light_message(self, message: str) -> None:
        with self._lock:
            self._scale_light_message = str(message)

    def set_scale_light_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.scale_light_enabled = bool(enabled)
        self._persist_scale_light()

    def set_scale_mode(self, mode: str) -> None:
        changed = False
        with self._lock:
            mode = str(mode).strip().lower()
            if self._scale_mode != mode:
                self._scale_mode = mode
                changed = True
        if changed:
            self._persist_scale_light()

    def set_scale_tonic_pc(self, pc: int) -> None:
        changed = False
        transpose_changed = False
        with self._lock:
            pc = int(pc) % 12
            if self._lock_tonic_position and self._scale_tonic_pc != pc:
                old_pc = self._scale_tonic_pc
                delta = (pc - old_pc + 6) % 12 - 6
                old_tr = self._transpose
                target_tr = self._clamp_transpose(old_tr + delta)
                actual_delta = target_tr - old_tr
                new_pc = (old_pc + actual_delta) % 12
                if target_tr != old_tr:
                    self._transpose = target_tr
                    transpose_changed = True
                if new_pc != old_pc:
                    self._scale_tonic_pc = new_pc
                    changed = True
            elif self._scale_tonic_pc != pc:
                self._scale_tonic_pc = pc
                changed = True
        if transpose_changed:
            self._emit_status()
        # Persist even when the selected tonic matches the runtime value. This
        # also repairs stale/missing config state after a reset or config reload.
        self._persist_scale_light()

    def set_lock_tonic_position(self, locked: bool) -> None:
        changed = False
        with self._lock:
            locked = bool(locked)
            if self._lock_tonic_position != locked:
                self._lock_tonic_position = locked
                changed = True
        if changed:
            self._emit_status()
        self._persist_scale_light()

    def set_high_row_octave_offset(self, semitones: int) -> None:
        with self._lock:
            self._high_row_octave_offset = int(semitones)
        self._emit_status()
        self._persist_overlay_layout()

    def set_lower_row_octave_offset(self, semitones: int) -> None:
        with self._lock:
            self._lower_row_octave_offset = int(semitones)
        self._emit_status()
        self._persist_overlay_layout()

    @staticmethod
    def _coerce_nav_action(action: str, vk: int) -> str:
        action = str(action).strip().lower()
        if action == "pitch":
            if vk == VK_PRIOR:
                return "pitch_up"
            if vk == VK_NEXT:
                return "pitch_down"
            return "pitch_up"
        return action

    def _ensure_nav_cc_binding(self, vk: int, cc: int | None = None) -> None:
        if vk not in (VK_DELETE, VK_PRIOR, VK_NEXT):
            return
        default = self._nav_cc_default.get(vk, 11)
        cc_num = default if cc is None else max(0, min(127, int(cc)))
        existing = self._nav_cc_by_vk.get(vk)
        if existing is not None:
            existing.cc_num = cc_num
            return
        block = {**self._del_cc_cfg, "enabled": True, "cc": cc_num}
        binding = self._hall_cc_binding_from_config(
            block, vk, cc_num, self._hall_vel_block
        )
        if binding is None:
            return
        self._hall_cc_bindings.append(binding)
        self._nav_cc_by_vk[vk] = binding

    def _apply_nav_pitch_mode(self, vk: int, action: str) -> None:
        if vk not in (VK_PRIOR, VK_NEXT):
            return
        direction = 1 if action == "pitch_up" else -1
        binding = self._nav_pitch_by_vk.get(vk)
        if binding is None:
            block = self._pgup_pitch_cfg if vk == VK_PRIOR else self._pgdn_pitch_cfg
            binding = self._hall_pitch_binding_from_config(
                block,
                vk,
                self._hall_vel_block,
                default_direction=direction,
                fixed_bend=False,
            )
            if binding is None:
                block = {**block, "enabled": True}
                binding = self._hall_pitch_binding_from_config(
                    block,
                    vk,
                    self._hall_vel_block,
                    default_direction=direction,
                    fixed_bend=False,
                )
            if binding is None:
                return
            self._hall_pitch_bindings.append(binding)
            if binding not in self._hall_pitch_poll_order:
                self._hall_pitch_poll_order.append(binding)
            self._nav_pitch_by_vk[vk] = binding
        binding.direction = direction
        binding.fixed_bend = False

    def _reconcile_nav_bindings(self) -> None:
        for vk in (VK_DELETE, VK_PRIOR, VK_NEXT):
            action = self._nav_action.get(vk, "off")
            if action == "cc":
                self._ensure_nav_cc_binding(vk)
            elif action == "expression" and vk == VK_DELETE:
                self._ensure_nav_cc_binding(vk, self._nav_cc_default[VK_DELETE])
            elif action in ("pitch_up", "pitch_down"):
                self._apply_nav_pitch_mode(vk, action)

    def set_nav_key_action(self, vk: int, action: str) -> None:
        action = self._coerce_nav_action(action, vk)
        if action not in (
            "off",
            "expression",
            "cc",
            "pitch",
            "pitch_up",
            "pitch_down",
        ):
            return
        with self._lock:
            if vk not in (VK_DELETE, VK_PRIOR, VK_NEXT):
                return
            self._nav_action[vk] = action
            if action == "cc":
                self._ensure_nav_cc_binding(vk)
            elif action == "expression" and vk == VK_DELETE:
                self._ensure_nav_cc_binding(vk, self._nav_cc_default[VK_DELETE])
            elif action in ("pitch_up", "pitch_down"):
                self._apply_nav_pitch_mode(vk, action)
        self._persist_nav_keys()

    def set_nav_cc_number(self, vk: int, cc: int) -> None:
        cc = max(0, min(127, int(cc)))
        with self._lock:
            self._ensure_nav_cc_binding(vk, cc)
        self._persist_nav_keys()

    def _clamp_transpose(self, semitones: int) -> int:
        return max(-24, min(24, int(semitones)))

    def set_transpose(self, semitones: int) -> None:
        changed = False
        with self._lock:
            target = self._clamp_transpose(semitones)
            if self._transpose != target:
                self._transpose = target
                changed = True
        if changed:
            self._emit_status()

    def nudge_transpose(self, delta: int) -> None:
        with self._lock:
            target = self._clamp_transpose(self._transpose + int(delta))
            if target == self._transpose:
                return
            self._transpose = target
        self._emit_status()

    def scale_light_params(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.scale_light_enabled,
                "layout": self.layout,
                "root_note": self.root_note,
                "transpose": self._transpose,
                "mode": self._scale_mode,
                "tonic_pc": self._scale_tonic_pc,
                "bottom_rows_semitones": self.bottom_rows_semitones,
                "scale_fun_keys": bool(self._scale_fun_keys),
                "true_janko": bool(self.true_janko),
            }

    def _vk_physical_down(self, vk: int) -> bool:
        if user32 is None:
            return False
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def _overlay_highlight_down_vks(self) -> set[int]:
        """Highlight set for the map UI: hook state only, never MIDI side effects."""
        down = set(self._overlay_down)
        if self.offsets:
            down.difference_update(self.offsets)
        down.difference_update(_OVERLAY_HALL_VKS)
        for _device, vk in self._held_notes:
            down.add(vk)
        for binding in self._hall_cc_bindings:
            if not binding.down:
                continue
            if (
                binding.vk == VK_SPACE
                and binding.last_value <= 0
                and not self._vk_physical_down(VK_SPACE)
            ):
                continue
            down.add(binding.vk)
        for binding in self._hall_pitch_bindings:
            if binding.down:
                down.add(binding.vk)
        if self._lwin_down or self._rwin_down:
            down.add(VK_LWIN)
        return down

    def overlay_snapshot(self) -> OverlaySnapshot:
        """Copy live state under the lock. Note names are formatted by the UI."""
        with self._lock:
            down = self._overlay_highlight_down_vks()
            space = self._hall_cc_for_vk(VK_SPACE)
            return OverlaySnapshot(
                visible=self.overlay_visible,
                armed=self.enabled,
                layout=self.layout,
                true_janko=self.true_janko,
                root_note=self.root_note,
                bottom_rows_semitones=self.bottom_rows_semitones,
                transpose=self._transpose,
                octave=self._octave.get(0, 0),
                high_row_octave_offset=self._high_row_octave_offset,
                lower_row_octave_offset=self._lower_row_octave_offset,
                f1_hold=bool(self._f_hold.get(VK_F1, False)),
                f2_hold=bool(self._f_hold.get(VK_F1 + 1, False)),
                lalt_hold=self._lalt,
                fn_hold=False,
                win_hold=False,
                lalt_semitones=-12 if self._top_modifier_down()[1] else 0,
                lctrl_semitones=-24 if self._top_modifier_down()[0] else 0,
                rctrl_semitones=self._rctrl_zone_semitones(),
                left_arrow_semitones=self._left_arrow_semitones(),
                f11_bend=self._hall_pitch_for_vk(VK_F1 + 10) is not None,
                f12_bend=self._hall_pitch_for_vk(VK_F1 + 11) is not None,
                down_vks=frozenset(down),
                velocity_presets=tuple(int(p) for p in self._velocity_model.presets),
                hall_velocity=self._hall_enabled,
                space_cc=None if space is None else int(space.cc_num),
                del_cc=self._overlay_cc_number(VK_DELETE),
                pgup_cc=self._overlay_cc_number(VK_PRIOR),
                pgdn_cc=self._overlay_cc_number(VK_NEXT),
                lctrl_cc=self._overlay_cc_number(VK_LCONTROL),
                pgdn_bend=self._hall_pitch_for_vk(VK_NEXT) is not None,
                rctrl_bend=self._hall_pitch_for_vk(VK_RCONTROL) is not None,
                lctrl_bend=self._hall_pitch_for_vk(VK_LCONTROL) is not None,
                win_bend=self._hall_pitch_for_vk(VK_LWIN) is not None,
                arrow_mode=self._arrow_mode,
                arrow_lr_cc=self._arrow_cfg.lr_cc,
                arrow_ud_cc=self._arrow_cfg.ud_cc,
                arrow_lr_value=(
                    None
                    if self._arrow_mode != "cc"
                    else cc_int(self._arrow_lr_value)
                ),
                arrow_ud_value=(
                    None
                    if self._arrow_mode != "cc"
                    else cc_int(self._arrow_ud_value)
                ),
                scale_light_enabled=self.scale_light_enabled,
                keyboard_rgb_supported=self.keyboard_rgb_supported(),
                scale_mode=self._scale_mode,
                scale_tonic_pc=self._scale_tonic_pc,
                lock_tonic_position=self._lock_tonic_position,
                scale_light_message=self._scale_light_message,
                scale_fun_keys=bool(self._scale_fun_keys),
                pgup_bend=self._nav_action.get(VK_PRIOR)
                in ("pitch", "pitch_up", "pitch_down"),
                f11_cc=self._overlay_cc_number(VK_F1 + 10),
                f12_cc=self._overlay_cc_number(VK_F1 + 11),
                nav_delete_action=str(self._nav_action.get(VK_DELETE, "off")),
                nav_pgup_action=str(self._nav_action.get(VK_PRIOR, "off")),
                nav_pgdn_action=str(self._nav_action.get(VK_NEXT, "off")),
                strike_cal_enabled=self._strike_calibration.enabled,
                strike_cal_midi_soft=int(self._strike_calibration.midi_soft),
                strike_cal_midi_hard=int(self._strike_calibration.midi_hard),
                strike_cal_signal_soft=float(self._strike_calibration.signal_soft),
                strike_cal_signal_hard=float(self._strike_calibration.signal_hard),
                strike_cal_hint=str(self._strike_calibration.ready_hint),
                strike_cal_sweep_active=self._calibration_sweep_active,
                strike_cal_sweep_samples=self.strike_calibration_sweep_samples(),
                strike_cal_sweep_min_samples=MIN_SWEEP_SAMPLES,
                strike_cal_knots=tuple(
                    (float(k.signal), int(k.midi))
                    for k in self._strike_calibration.knots
                ),
                strike_cal_cluster_active=self._calibration_cluster_active,
                strike_cal_cluster_samples=len(self._calibration_cluster_samples),
                strike_cal_cluster_count=len(self._calibration_clusters),
                strike_cal_clusters=tuple(
                    (float(c.median), float(c.spread))
                    for c in self._calibration_clusters
                ),
                settings_midi_port=str(self._midi_port_name),
                settings_midi_channel=int(self.midi.channel),
                settings_dual_channel=bool(self.dual_channel),
                settings_channel_high_rows=int(self.channel_high_rows),
                settings_space_sustain_both=bool(self.space_sustain_both),
                settings_actuation_raw=int(self._hall_actuation_raw),
                settings_stroke_max_ms=int(round(self.settings_stroke_max_ms())),
                settings_aftertouch_enabled=bool(self._aftertouch_enabled),
                settings_aftertouch_deadzone=float(self._aftertouch_curve.deadzone),
                settings_space_pedal_enabled=bool(self._space_pedal_enabled),
                settings_space_pedal_invert=bool(self._space_invert),
                settings_overlay_always_on_top=bool(self._overlay_always_on_top),
                settings_start_armed=bool(self._start_armed_pref),
                settings_sharps_as_flats=bool(self._sharps_as_flats),
            )

    def _overlay_cc_number(self, vk: int) -> int | None:
        binding = self._hall_cc_for_vk(vk)
        if binding is None:
            return None
        return int(binding.cc_num)

    def _overlay_event_vks(self, vk: int, flags: int, is_up: bool) -> tuple[int, ...]:
        if vk in (VK_SHIFT, VK_LSHIFT, VK_RSHIFT):
            return modifier_event_vks(
                vk, flags, is_up, self._tgl_lshift, self._tgl_rshift
            )
        if vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
            return modifier_event_vks(
                vk, flags, is_up, self._tgl_lctrl, self._tgl_rctrl
            )
        if vk in (VK_MENU, VK_LMENU, VK_RMENU):
            return modifier_event_vks(vk, flags, is_up, self._lalt, self._ralt)
        return (vk,)

    def _sync_overlay_down(self, vk: int, flags: int, is_up: bool) -> None:
        for target in self._overlay_event_vks(vk, flags, is_up):
            if is_up:
                self._overlay_down.discard(target)
            else:
                self._overlay_down.add(target)

    def _ingest_dedupe_token(self, vk: int, flags: int, is_up: bool) -> tuple[int, bool]:
        """Collapse generic vs left/right modifier VKs from hook vs raw input."""
        vk = int(vk)
        if vk in _MODIFIER_LR or vk in (
            VK_LSHIFT,
            VK_RSHIFT,
            VK_LCONTROL,
            VK_RCONTROL,
            VK_LMENU,
            VK_RMENU,
        ):
            vk = canonical_modifier_vk(vk, flags)
        return vk, bool(is_up)

    def _ingest_key(
        self, vk: int, flags: int, is_up: bool, device: int = 0
    ) -> bool:
        """Single entry for hook + raw; drops duplicate hook/raw delivery."""
        token = self._ingest_dedupe_token(vk, flags, is_up)
        now = time.perf_counter()
        is_up_b = token[1]
        if not is_up_b:
            last = self._key_ingest_last.get(token)
            if last is not None and (now - last) < 0.03:
                return False
        self._key_ingest_last[token] = now
        ate = self._handle_key(vk, flags, is_up, device)
        if is_up_b or vk not in (VK_MENU, VK_LMENU, VK_RMENU):
            self._reconcile_modifier_hold_from_keyboard()
        return ate

    def _reconcile_modifier_hold_from_keyboard(self) -> None:
        """Drop Alt holds when the OS key map says Alt is up (non-swallowed paths only).

        Armed Alt is swallowed, so it usually does not appear in ``GetKeyboardState``.
        In that case hook/raw ``_lalt`` / ``_swallow_lalt`` are the source of truth until
        an explicit key-up is processed.
        """
        if user32 is None:
            return
        state = (ctypes.c_ubyte * 256)()
        if not user32.GetKeyboardState(state):
            return

        def down(vk: int) -> bool:
            return bool(state[vk & 0xFF] & 0x80)

        alt_down = (
            down(VK_LMENU) or down(VK_RMENU) or down(VK_MENU)
        )
        if alt_down:
            return
        if self._lalt and self._swallow_lalt:
            return
        if self._ralt and self._swallow_ralt:
            return
        if self._lalt:
            self._lalt = False
            self._swallow_lalt = False
        if self._ralt:
            self._ralt = False
            self._swallow_ralt = False

    def _handle_key(self, vk: int, flags: int, is_up: bool, device: int = 0) -> bool:
        scroll_was_down = VK_SCROLL in self._overlay_down
        self._sync_overlay_down(vk, flags, is_up)
        if vk == VK_SCROLL:
            if not is_up and not scroll_was_down:
                self.overlay_visible = not self.overlay_visible
            return True
        self._track_toggle_modifiers(vk, flags, is_up)
        arm = self._handle_arm_chord_key(vk, flags, is_up, device)
        if arm is not None:
            return arm
        if vk in (VK_LWIN, VK_RWIN):
            return self._handle_win(vk, is_up)
        if vk == VK_ESCAPE:
            if self.enabled and self._scale_fun_keys_active():
                return self._handle_scale_fun_note(VK_ESCAPE, is_up, device)
            return self._handle_escape(is_up)
        if self._is_left_alt(vk, flags) or self._is_right_alt(vk, flags):
            return self._handle_alt(vk, flags, is_up)
        if not self.enabled:
            return False
        if (self._lwin_down or self._rwin_down) and vk in (VK_1, VK_2):
            if not is_up:
                if vk == VK_1:
                    self._arrow_mode = "transpose"
                    self.on_status("  arrows → transpose (Win+1)")
                else:
                    self._arrow_mode = "cc"
                    if not self._hall_reader_ready():
                        self.on_status(
                            "  arrows → CC (Win+2); hall reader not ready — no depth rate"
                        )
                    else:
                        self.on_status("  arrows → CC (Win+2)")
                self._emit_status()
            return True
        if vk in (VK_SHIFT, VK_LSHIFT, VK_RSHIFT):
            left_down, right_down = self._shift_held_for_event(device)
            targets = modifier_event_vks(vk, flags, is_up, left_down, right_down)
            ate = False
            for target in targets:
                if target in self.offsets:
                    ate = self._handle_mapped_note(target, is_up, device) or ate
            if ate:
                return True
        if self._scale_fun_keys_active() and VK_F1 <= vk <= VK_F12:
            if vk == VK_F1 and self._handle_f1_key(is_up):
                return True
            self._handle_scale_fun_note(vk, is_up, device)
            return True
        if VK_F1 <= vk <= VK_F12:
            return self._handle_function_key(vk, is_up)
        if self._is_left_ctrl(vk, flags) or self._is_right_ctrl(vk, flags):
            return self._handle_ctrl(vk, flags, is_up)
        if vk in (VK_LEFT, VK_RIGHT, VK_UP, VK_DOWN):
            return self._handle_arrow(vk, is_up, device)
        if vk == VK_SPACE:
            return self._handle_space(is_up, device)
        if vk in (VK_DELETE, VK_PRIOR, VK_NEXT):
            return self._handle_nav_key(vk, is_up)
        if vk == VK_FN:
            return self._handle_fn_octave(is_up)
        if vk in self.offsets:
            return self._handle_mapped_note(vk, is_up, device)
        return False

    def _handle_win(self, vk: int, is_up: bool) -> bool:
        """Swallow Win while armed. It is not an octave or bend key."""
        if not self.enabled:
            return False
        if vk == VK_LWIN:
            self._lwin_down = not is_up
        elif vk == VK_RWIN:
            self._rwin_down = not is_up
        else:
            return False
        return True

    def _sync_pitch_binding(self, binding: _HallPitchBinding, active: bool) -> None:
        """Arm or release hall pitch. ``active`` is the held state of that control."""
        if binding.fixed_bend:
            binding.down = active
            if not active:
                self._send_hall_pitch_center(binding)
                binding.last_pitch = -1
            else:
                binding.last_pitch = -1
            return
        if not self._hall_reader_ready():
            return
        if active and not binding.down:
            self._handle_hall_pitch(binding.vk, False)
        elif not active and binding.down:
            self._handle_hall_pitch(binding.vk, True)

    def _handle_fn_octave(self, _is_up: bool) -> bool:
        """Swallow Fn while armed. It has no musical mapping."""
        if not self.enabled:
            return False
        return True

    def _handle_escape(self, is_up: bool) -> bool:
        return self.enabled

    def _handle_nav_key(self, vk: int, is_up: bool) -> bool:
        action = self._nav_action.get(vk, "off")
        if action in ("pitch", "pitch_up", "pitch_down"):
            if vk in self._nav_pitch_by_vk:
                return self._handle_hall_pitch(vk, is_up)
        elif action in ("expression", "cc"):
            if vk in self._nav_cc_by_vk:
                return self._handle_hall_cc(vk, is_up)
        elif action == "off":
            return False
        return self.enabled

    def _handle_scale_fun_note(self, vk: int, is_up: bool, device: int = 0) -> bool:
        if not self._scale_fun_keys_active():
            return False
        idx = scale_fun_degree_index(vk)
        if idx is None:
            return True
        if is_up:
            self._release_note_key(vk, device)
            return True
        number_midis = tuple(
            self._natural_note(vk, device) for vk in COLUMN_NUMBER_VKS
        )
        q_midis = tuple(self._natural_note(vk, device) for vk in COLUMN_Q_VKS)
        note = scale_fun_midi_at_index(
            idx,
            number_midis,
            q_midis,
            tonic_pc=self._scale_tonic_pc,
            mode=self._scale_mode,
        )
        if note is None:
            return True
        return self._handle_note(vk, is_up, device, fixed_note=note)

    def _function_key_edge(self, vk: int, is_up: bool, on_press) -> bool:
        if is_up:
            self._f_hold[vk] = False
            return True
        if self._f_hold[vk]:
            return True
        self._f_hold[vk] = True
        on_press()
        return True

    def _alt_held_for_f_key(self) -> bool:
        if self._lalt or self._ralt:
            return True
        if user32 is None:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_LMENU) & 0x8000
            or user32.GetAsyncKeyState(VK_RMENU) & 0x8000
        )

    def _handle_f1_key(self, is_up: bool) -> bool:
        """Default: hold F1 for −8ve dual. Alt+F1: sticky (always on). Plain F1 down exits sticky."""
        if is_up:
            if self._f1_sticky_mode:
                return True
            return False
        if self._alt_held_for_f_key():
            if self._f1_sticky_mode:
                return True
            self._f1_sticky_mode = True
            self._f_hold[VK_F1] = True
            self._sync_f_dual_after_f_key(is_up=False)
            if self.debug:
                self.on_status("  F1 sticky on (−8ve always)")
            self._emit_status()
            return True
        if self._f1_sticky_mode:
            self._f1_sticky_mode = False
            self._f_hold[VK_F1] = False
            self._sync_f_dual_after_f_key(is_up=True)
            if self.debug:
                self.on_status("  F1 sticky off (hold F1 for −8ve)")
            self._emit_status()
            return True
        return False

    def _handle_function_key(self, vk: int, is_up: bool) -> bool:
        sf = self._scale_fun_keys_active()
        if vk == VK_F1 and not sf:
            if self._handle_f1_key(is_up):
                return True
        if not sf and vk <= VK_F1 + 1:
            if is_up:
                self._f_hold[vk] = False
                self._sync_f_dual_after_f_key(is_up=True)
                self._emit_status()
            elif not self._f_hold[vk]:
                self._f_hold[vk] = True
                self._sync_f_dual_after_f_key(is_up=False)
                if self.debug:
                    which = "−8ve" if vk == VK_F1 else "+8ve"
                    self.on_status(
                        f"  F{vk - VK_F1 + 1} hold → top hand adds octave {which} at note-on"
                    )
                self._emit_status()
            return True
        if sf and VK_F1 <= vk <= VK_F12:
            return True
        if not sf and vk <= VK_F1 + 3:

            def _top_oct() -> None:
                if vk == VK_F1 + 2:
                    self._high_row_octave_offset -= 12
                else:
                    self._high_row_octave_offset += 12
                if self.debug:
                    self.on_status(
                        f"  F{vk - VK_F1 + 1} → top row {self._high_row_octave_offset:+d} (persistent)"
                    )
                self._emit_status()

            return self._function_key_edge(vk, is_up, _top_oct)
        if not sf and vk <= VK_F1 + 5:

            def _bottom_oct() -> None:
                if vk == VK_F1 + 4:
                    self._lower_row_octave_offset -= 12
                else:
                    self._lower_row_octave_offset += 12
                if self.debug:
                    self.on_status(
                        f"  F{vk - VK_F1 + 1} → bottom row {self._lower_row_octave_offset:+d} (persistent)"
                    )
                self._emit_status()

            return self._function_key_edge(vk, is_up, _bottom_oct)
        if not sf and self._hall_enabled and vk in (VK_F1 + 8, VK_F1 + 9):

            def _transpose_step() -> None:
                self.nudge_transpose(-1 if vk == VK_F1 + 8 else 1)

            return self._function_key_edge(vk, is_up, _transpose_step)
        if not sf and self._hall_enabled and vk in (VK_F1 + 10, VK_F1 + 11):
            binding = self._hall_pitch_for_vk(vk)
            if binding is not None:
                self._f_hold[vk] = not is_up
                self._sync_pitch_binding(binding, not is_up)
                self._emit_status()
                return True
        presets = self._velocity_model.presets
        if self._hall_enabled and (vk < VK_F1 + 6 or vk > VK_F1 + 7):
            return True
        if not self._hall_enabled and (vk < VK_F1 + 6 or vk > VK_F1 + 11):
            return True
        preset_index = vk - (VK_F1 + 6)

        def _preset() -> None:
            if preset_index < len(presets):
                self._velocity_model.set_base_level(presets[preset_index])
                self._emit_status()

        return self._function_key_edge(vk, is_up, _preset)

    def _handle_ctrl(self, vk: int, flags: int, is_up: bool) -> bool:
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_CONTROL,
            left_vk=VK_LCONTROL,
            right_vk=VK_RCONTROL,
            left_attr="_lctrl",
            right_attr="_rctrl",
        )
        left = self._is_left_ctrl(vk, flags)
        lctrl_cc = self._hall_cc_for_vk(VK_LCONTROL)
        if (
            left
            and lctrl_cc is not None
            and self.enabled
            and self._hall_reader_ready()
        ):
            self._handle_hall_cc(VK_LCONTROL, is_up)
            self._emit_status()
            return True
        self._emit_status()
        return True

    def _handle_alt(self, vk: int, flags: int, is_up: bool) -> bool:
        left = self._is_left_alt(vk, flags)
        if is_up:
            swallow = (self._lalt and self._swallow_lalt) or (
                self._ralt and self._swallow_ralt
            )
        else:
            if left and self._lalt:
                return self._swallow_lalt
            if not left and self._ralt:
                return self._swallow_ralt
            eat = self.enabled
            if left:
                self._swallow_lalt = eat
                if self.enabled and self.debug:
                    self.on_status(
                        "  LAlt hold → top rows −12 semitones at note-on"
                    )
            else:
                self._swallow_ralt = eat
        self._track_lr_pair(
            vk,
            flags,
            is_up,
            generic=VK_MENU,
            left_vk=VK_LMENU,
            right_vk=VK_RMENU,
            left_attr="_lalt",
            right_attr="_ralt",
        )
        if is_up:
            if not self._lalt:
                self._swallow_lalt = False
            if not self._ralt:
                self._swallow_ralt = False
        if self.enabled:
            self._emit_status()
        return swallow if is_up else eat

    def _arrow_cc_status(self) -> str:
        if self._arrow_mode != "cc":
            return ""
        lr = cc_int(self._arrow_lr_value)
        ud = cc_int(self._arrow_ud_value)
        return (
            f" CC{self._arrow_cfg.lr_cc}={lr}"
            f" CC{self._arrow_cfg.ud_cc}={ud}"
        )

    def _clear_arrow_key_state(self) -> None:
        self._left_arrow = False
        if self._hall_analog is not None:
            for vk in (*LR_PAIR, *UD_PAIR):
                if vk in self._arrow_stroke:
                    self._hall_analog.set_key_pressed(vk, False)
        self._arrow_lr_pair.clear()
        self._arrow_ud_pair.clear()
        self._arrow_stroke.clear()

    def _arm_arrow_stroke(self, vk: int) -> None:
        if not self._hall_reader_ready() or self._hall_analog is None:
            return
        _t, raw, _slot = self._hall_analog.read_travel_detail(vk)
        cfg = self._arrow_cfg
        scale = self._hall_analog.travel_scale_max()
        effective_floor = cfg.raw_min + cfg.deadzone_raw
        stroke_peak = max(0, raw)
        press_ceiling = max(scale, stroke_peak, effective_floor + 200)
        self._arrow_stroke[vk] = _AftertouchStroke(
            stroke_peak=stroke_peak,
            press_ceiling=press_ceiling,
        )
        self._hall_analog.set_key_pressed(vk, True)

    def _release_arrow_stroke(self, vk: int) -> None:
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        self._arrow_stroke.pop(vk, None)

    def _poll_arrow_cc(self) -> None:
        if self._arrow_mode != "cc" or not self.enabled:
            return
        if not self._hall_reader_ready() or self._hall_analog is None:
            return
        now = time.monotonic()
        dt = now - self._arrow_cc_last_poll
        self._arrow_cc_last_poll = now
        if dt <= 0.0:
            return
        cfg = self._arrow_cfg
        ch = cfg.channel if cfg.channel is not None else self._lead_channel()
        axes: list[tuple[ArrowPair, str, int, float, int]] = [
            (self._arrow_lr_pair, "lr", cfg.lr_cc, self._arrow_lr_value, self._arrow_lr_sent),
            (self._arrow_ud_pair, "ud", cfg.ud_cc, self._arrow_ud_value, self._arrow_ud_sent),
        ]
        for pair, _axis, cc_num, value, sent in axes:
            winner = pair.winner_vk()
            if winner is None:
                continue
            _travel, raw, slot = self._hall_analog.read_travel_detail(winner)
            if slot < 0:
                continue
            stroke = self._arrow_stroke.get(winner)
            if stroke is None:
                self._arm_arrow_stroke(winner)
                stroke = self._arrow_stroke.get(winner)
            if stroke is None:
                continue
            stroke.stroke_peak = max(stroke.stroke_peak, raw)
            rate_eff, t_depth, raw_max = arrow_rate_per_second(
                raw,
                stroke.stroke_peak,
                stroke.press_ceiling,
                cfg,
                release_raw=self._hall_release_raw,
            )
            direction = direction_for_vk(winner)
            new_value = integrate_cc(value, direction, 1.0, rate_eff, dt)
            mapped, changed = cc_value_changed(sent, new_value)
            if _axis == "lr":
                self._arrow_lr_value = new_value
                if changed:
                    self._arrow_lr_sent = mapped
                    self.midi.control_change(cc_num, mapped, ch)
            else:
                self._arrow_ud_value = new_value
                if changed:
                    self._arrow_ud_sent = mapped
                    self.midi.control_change(cc_num, mapped, ch)
            if changed and (cfg.debug or self.debug or self._hall_log):
                self.on_status(
                    f"  arrow CC{cc_num} vk=0x{winner:02x} rate={rate_eff:.1f}/s→{mapped}"
                )

    def _handle_arrow(self, vk: int, is_up: bool, device: int = 0) -> bool:
        if self._arrow_mode == "cc":
            if vk in LR_PAIR:
                pair = self._arrow_lr_pair
            elif vk in UD_PAIR:
                pair = self._arrow_ud_pair
            else:
                return True
            if is_up:
                pair.key_up(vk)
                self._release_arrow_stroke(vk)
            else:
                pair.key_down(vk)
                self._arm_arrow_stroke(vk)
            return True
        if vk == VK_LEFT:
            self._left_arrow = not is_up
            self._emit_status()
            return True
        if is_up:
            return True
        if vk == VK_UP:
            self._octave[device] = self._octave.get(device, 0) + 12
        elif vk == VK_DOWN:
            self._octave[device] = self._octave.get(device, 0) - 12
        self._emit_status()
        return True

    def _hall_cc_binding_from_config(
        self,
        block: dict | None,
        vk: int,
        default_cc: int,
        vel_block: dict,
    ) -> _HallCcBinding | None:
        cfg = dict(block or {})
        if not cfg.get("enabled", False):
            return None
        ch = cfg.get("channel")
        channel = None if ch in (None, "null") else int(ch)
        raw_min = cfg.get("raw_min")
        rest = self._hall_rest_raw if raw_min in (None, "null") else max(0, int(raw_min))
        dz_cfg = cfg.get("deadzone_raw")
        if dz_cfg in (None, "null"):
            # Sit just under typical rest ADC (R85 ~12–25): start CC above rest flutter.
            deadzone_raw = max(0, self._hall_rest_raw + 6)
        else:
            deadzone_raw = max(0, int(dz_cfg))
        norm_dead = float(cfg.get("deadzone", 0.0))
        curve = TravelCurve.from_dict({**vel_block, "deadzone": norm_dead})
        return _HallCcBinding(
            vk=vk,
            cc_num=int(cfg.get("cc", default_cc)),
            channel=channel,
            curve=curve,
            raw_min=rest,
            deadzone_raw=deadzone_raw,
            debug=bool(cfg.get("debug", False)),
            invert=bool(cfg.get("invert", False)),
        )

    @staticmethod
    def _hall_cc_value(binding: _HallCcBinding, value: int) -> int:
        v = max(0, min(127, int(value)))
        if binding.invert:
            return 127 - v
        return v

    def _hall_pitch_binding_from_config(
        self,
        block: dict | None,
        vk: int,
        vel_block: dict,
        *,
        default_direction: int = 1,
        fixed_bend: bool = False,
    ) -> _HallPitchBinding | None:
        cfg = dict(block or {})
        if not cfg.get("enabled", False):
            return None
        ch = cfg.get("channel")
        channel = None if ch in (None, "null") else int(ch)
        raw_min = cfg.get("raw_min")
        rest = self._hall_rest_raw if raw_min in (None, "null") else max(0, int(raw_min))
        dz_cfg = cfg.get("deadzone_raw")
        if dz_cfg in (None, "null"):
            deadzone_raw = max(0, self._hall_rest_raw + 6)
        else:
            deadzone_raw = max(0, int(dz_cfg))
        norm_dead = float(cfg.get("deadzone", 0.0))
        curve = TravelCurve.from_dict({**vel_block, "deadzone": norm_dead})
        semitones = float(cfg.get("semitones", 2.0))
        direction = default_direction
        dir_cfg = cfg.get("direction")
        if isinstance(dir_cfg, str):
            if dir_cfg.strip().lower() in ("down", "-", "negative"):
                direction = -1
            elif dir_cfg.strip().lower() in ("up", "+", "positive"):
                direction = 1
        elif dir_cfg is not None:
            direction = -1 if int(dir_cfg) < 0 else 1
        if cfg.get("binary") is True or cfg.get("fixed_bend") is True:
            fixed_bend = True
        return _HallPitchBinding(
            vk=vk,
            channel=channel,
            curve=curve,
            raw_min=rest,
            deadzone_raw=deadzone_raw,
            semitones=semitones,
            direction=int(direction),
            fixed_bend=bool(fixed_bend),
            debug=bool(cfg.get("debug", False)),
        )

    def _hall_pitch_for_vk(self, vk: int) -> _HallPitchBinding | None:
        for binding in self._hall_pitch_bindings:
            if binding.vk == vk:
                return binding
        return None

    def _active_hall_pitch_binding(self) -> _HallPitchBinding | None:
        for binding in self._hall_pitch_poll_order:
            if binding.down:
                return binding
        return None

    def _hall_cc_for_vk(self, vk: int) -> _HallCcBinding | None:
        for binding in self._hall_cc_bindings:
            if binding.vk == vk:
                return binding
        return None

    def _poll_hall_cc(self) -> None:
        if not self._hall_cc_bindings:
            return
        scale = self._hall_analog.travel_scale_max()
        for binding in self._hall_cc_bindings:
            if not binding.down:
                continue
            _travel, raw, slot = self._hall_analog.read_travel_detail(binding.vk)
            if slot < 0:
                if (
                    binding.vk == VK_SPACE
                    and self._hall_analog is not None
                    and self._vk_physical_down(VK_SPACE)
                ):
                    self._hall_analog.set_key_pressed(VK_SPACE, True)
                    _travel, raw, slot = self._hall_analog.read_travel_detail(
                        binding.vk
                    )
                if slot < 0:
                    continue
            raw_min = binding.raw_min
            binding.stroke_peak = max(binding.stroke_peak, raw)
            effective_floor = raw_min + binding.deadzone_raw
            if raw <= self._hall_release_raw or raw <= effective_floor:
                value = 0
            else:
                raw_max = max(
                    binding.press_ceiling,
                    binding.stroke_peak,
                    effective_floor + 1,
                )
                value = cc127_from_raw_range(
                    raw,
                    raw_min,
                    raw_max,
                    binding.curve,
                    deadzone_raw=binding.deadzone_raw,
                )
            mapped = self._hall_cc_value(binding, value)
            if binding.vk == VK_SPACE:
                self._update_space_cc_sustain_state(mapped)
                self._append_space_cc_sample(mapped)
            if mapped != binding.last_value:
                ch = (
                    binding.channel
                    if binding.channel is not None
                    else self._lead_channel()
                )
                self.midi.control_change(binding.cc_num, mapped, ch)
                binding.last_value = mapped
                if binding.debug or self.debug or self._hall_log:
                    span = max(1, max(scale, binding.stroke_peak) - effective_floor)
                    t = max(0.0, min(1.0, (raw - effective_floor) / float(span)))
                    self.on_status(
                        f"  cc{binding.cc_num} raw={raw} floor={effective_floor} "
                        f"peak={binding.stroke_peak} scale={scale} t={t:.3f}→{mapped}"
                        f"{' inv' if binding.invert else ''}"
                    )

    def _poll_hall_pitch(self) -> None:
        binding = self._active_hall_pitch_binding()
        if binding is None:
            return
        ch = (
            binding.channel
            if binding.channel is not None
            else self._lead_channel()
        )
        if binding.fixed_bend:
            if not binding.down:
                return
            from mouse_cc import PITCH_MAX

            pitch = 0 if binding.direction < 0 else PITCH_MAX
            if pitch != binding.last_pitch:
                self._pitch = float(pitch)
                self.midi.pitch_bend(pitch, ch)
                self._last_pitch = pitch
                binding.last_pitch = pitch
            return
        _travel, raw, slot = self._hall_analog.read_travel_detail(binding.vk)
        if slot < 0:
            return
        raw_min = binding.raw_min
        binding.stroke_peak = max(binding.stroke_peak, raw)
        effective_floor = raw_min + binding.deadzone_raw
        if raw <= self._hall_release_raw or raw <= effective_floor:
            pitch = PITCH_CENTER
        else:
            raw_max = max(
                binding.press_ceiling,
                binding.stroke_peak,
                effective_floor + 1,
            )
            pitch = pitch_bend_from_raw_range(
                raw,
                raw_min,
                raw_max,
                binding.curve,
                deadzone_raw=binding.deadzone_raw,
                semitones=binding.semitones,
                direction=binding.direction,
            )
        if pitch != binding.last_pitch:
            self._pitch = float(pitch)
            self.midi.pitch_bend(pitch, ch)
            self._last_pitch = pitch
            binding.last_pitch = pitch
            if binding.debug or self.debug or self._hall_log:
                self.on_status(
                    f"  pitch vk={binding.vk} raw={raw} floor={effective_floor} "
                    f"dir={binding.direction}→{pitch}"
                )

    def _send_hall_cc_value(self, binding: _HallCcBinding, value: int) -> None:
        mapped = self._hall_cc_value(binding, value)
        if mapped == binding.last_value:
            return
        ch = (
            binding.channel
            if binding.channel is not None
            else self._lead_channel()
        )
        self.midi.control_change(binding.cc_num, mapped, ch)
        binding.last_value = mapped

    def _send_hall_pitch_center(self, binding: _HallPitchBinding) -> None:
        if binding.last_pitch == PITCH_CENTER:
            return
        ch = (
            binding.channel
            if binding.channel is not None
            else self._lead_channel()
        )
        self._pitch = float(PITCH_CENTER)
        self.midi.pitch_bend(PITCH_CENTER, ch)
        self._last_pitch = PITCH_CENTER
        binding.last_pitch = PITCH_CENTER

    def _hall_binding_set_down(self, binding: _HallCcBinding | _HallPitchBinding) -> None:
        binding.down = True
        _t, raw, _slot = self._hall_analog.read_travel_detail(binding.vk)
        binding.stroke_peak = max(0, raw)
        scale = self._hall_analog.travel_scale_max()
        effective_floor = binding.raw_min + binding.deadzone_raw
        binding.press_ceiling = max(scale, binding.stroke_peak, effective_floor + 200)
        self._hall_analog.set_key_pressed(binding.vk, True)

    def _handle_hall_pitch(self, vk: int, is_up: bool) -> bool:
        binding = self._hall_pitch_for_vk(vk)
        if binding is None or not self._hall_reader_ready():
            return False
        if is_up:
            binding.down = False
            if self._hall_analog is not None:
                self._hall_analog.set_key_pressed(vk, False)
            self._send_hall_pitch_center(binding)
            binding.stroke_peak = 0
            binding.press_ceiling = 0
            binding.last_pitch = -1
            return True
        self._hall_binding_set_down(binding)
        binding.last_pitch = -1
        return True

    def _handle_hall_cc(self, vk: int, is_up: bool) -> bool:
        binding = self._hall_cc_for_vk(vk)
        if binding is None or not self._hall_reader_ready():
            return False
        if is_up:
            binding.down = False
            if self._hall_analog is not None:
                self._hall_analog.set_key_pressed(vk, False)
            self._send_hall_cc_value(binding, 0)
            binding.stroke_peak = 0
            binding.press_ceiling = 0
            binding.last_value = -1
            if vk == VK_SPACE:
                self._space_cc_sustain_engaged = False
                self._update_space_cc_sustain_state(0)
                self._space_cc_samples.clear()
                self._sync_space_sustain_latch()
            return True
        self._hall_binding_set_down(binding)
        binding.last_value = -1
        if vk == VK_SPACE:
            self._space_cc_sustain_engaged = True
            self._space_sustain_engaged = True
        return True

    def _handle_space(self, is_up: bool, device: int = 0) -> bool:
        if (
            self.enabled
            and self._hall_cc_for_vk(VK_SPACE) is not None
            and self._hall_reader_ready()
        ):
            return self._handle_hall_cc(VK_SPACE, is_up)
        if is_up:
            if self._space:
                self._space = False
                if self.dual_channel:
                    self._emit_space_sustain()
                else:
                    self.midi.sustain(
                        self._space_midi_sustain_active(),
                        self._space_sustain_channel(),
                    )
                self._sync_space_sustain_latch()
            return True
        if self._space:
            return True
        self._space = True
        if self.dual_channel:
            self._emit_space_sustain()
        else:
            self.midi.sustain(
                self._space_midi_sustain_active(),
                self._space_sustain_channel(),
            )
        self._space_sustain_engaged = self._space_midi_sustain_active()
        return True

    def _handle_note(
        self,
        vk: int,
        is_up: bool,
        device: int = 0,
        *,
        fixed_note: int | None = None,
    ) -> bool:
        key = (device, vk)
        if is_up:
            if self._hall_enabled and self._hall_analog is not None:
                self._hall_analog.set_key_pressed(vk, False)
            self._release_note_key(vk, device)
            return True
        if key in self._held_notes:
            return True
        if key in self._sustained:
            self._held_notes[key] = self._sustained.pop(key)
            self._held_dual_notes[key] = self._sustained_dual.pop(key, ())
            self._repair_f_dual_on_sustain_reattack(vk, device)
            self._aftertouch_register_note_on(vk, device)
            return True
        note = fixed_note if fixed_note is not None else self._natural_note(vk, device)
        if note is None:
            return True
        if self._hall_enabled and self._hall_reader_ready():
            features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
            vel = self._strike_midi_velocity(features)
            self._hall_analog.set_key_pressed(vk, True)
        else:
            vel = self._velocity_model.sample(hold_delta=self._sample_hold_delta_for_vk(vk))
            features = None
        if self._hall_enabled and self._hall_log and self._hall_reader_ready() and features:
            self.on_status(
                f"  he strike vk=0x{vk:02x} dRaw={features.delta_raw:.0f}/"
                f"{features.window_ms:.1f}ms spd={features.speed_raw_per_ms:.1f}/ms "
                f"raw_peak={features.raw_peak} vel={vel}{features.log_suffix()}"
            )
        self.midi.note_on(note, vel, self._channel_for_vk(vk, device))
        self._held_notes[key] = note
        self._emit_dual_notes(vk, device, note, vel)
        self._arm_aftertouch_stroke(vk, key)
        self._aftertouch_register_note_on(vk, device)
        if self.debug:
            self.on_status(
                f"  note-on {note} vel={vel} held={list(self._held_notes.values())}"
            )
        return True
