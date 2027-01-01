"""Low-level keyboard hook: notes, sustain, velocity Alts, Ctrl+Shift+arm toggle."""

from __future__ import annotations

import copy
import ctypes
import sys
import threading
import time
from collections import deque
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from aftertouch_channel import MpeChannelAllocator, last_held_key_in_order
from mpe_chord_slide import (
    ActiveGlide,
    MpeChordSlideSession,
    OriginVoice,
    PendingGlideBranch,
    TargetKey,
    WaitingGlideVoice,
    build_slide_voices,
    he_bottom_threshold,
    he_slide_progress,
    highest_sounding_pitch,
    pick_closest_waiting_voice,
    semitones_to_pb,
    smooth_slide_progress,
)
from key_remaps import (
    KeyRemap,
    default_key_remaps,
    is_protected_vk,
    key_remap_to_dict,
    key_remaps_to_config,
    parse_key_remap,
    parse_key_remaps_config,
)
from keymap import (
    HIGH_ROW_VKS,
    LOW_ROW_VKS,
    lower_octave_shift_vks_for,
    apply_bottom_rows_offset,
    offsets_for,
    parse_arm_chord_vk,
    resolve_mapped_midi_note,
    upper_octave_shift_vks_for,
)
from overlay_model import OverlaySnapshot
from midi_out import MidiOut
from scale_fun_keys import (
    COLUMN_NUMBER_VKS,
    COLUMN_Q_VKS,
    scale_fun_degree_index,
    scale_fun_midi_at_index,
)
from travel_curve import TravelCurve, cc127_from_raw_range, pitch_bend_from_raw_range
from hall_calibration_ctl import StrikeCalibrationController
from hall_expression import (
    _HallCcBinding,
    _HallPitchBinding,
    compute_cc_for_binding,
    compute_pitch_for_binding,
    compute_pitch_semitones_for_binding,
    hall_binding_release,
    hall_binding_set_down,
    hall_cc_binding_from_config,
    hall_cc_value,
)
from strike_calibration import MIN_SWEEP_SAMPLES, StrikeCalibration
from strike_estimators import StrikeFeatures
from strike_velocity import HallStrikeConfig
from strum import (
    StrumSession,
    StrumStep,
    build_strum_schedule,
    sort_strum_targets,
    strum_step_ms_from_velocity,
)
from velocity_sample import (
    FixedVelocity,
    HumanizeVelocity,
    VelocityModel,
    clamp_velocity,
)
from mouse_cc import PITCH_CENTER, PITCH_MAX

from hook_modifiers import (
    FLUSH_MODIFIER_VKS,
    HC_ACTION,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    KBDLLHOOKSTRUCT,
    LLKHF_EXTENDED,
    LLKHF_INJECTED,
    LLKHF_UP,
    RESTORE_EXTRA_VKS,
    VK_BACK,
    VK_CAPITAL,
    VK_CONTROL,
    VK_DELETE,
    VK_DOWN,
    VK_ESCAPE,
    VK_F1,
    VK_F11,
    VK_F12,
    VK_LCONTROL,
    VK_LEFT,
    VK_LMENU,
    VK_LSHIFT,
    VK_LWIN,
    VK_MENU,
    VK_NEXT,
    VK_PRIOR,
    VK_RCONTROL,
    VK_RETURN,
    VK_RIGHT,
    VK_RMENU,
    VK_RSHIFT,
    VK_RWIN,
    VK_SCROLL,
    VK_SHIFT,
    VK_SPACE,
    VK_TAB,
    VK_UP,
    WH_KEYBOARD_LL,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_SYSKEYDOWN,
    WM_SYSKEYUP,
    _MODIFIER_LR,
    _OS_EXTENDED_VKS,
    canonical_modifier_vk,
    modifier_event_vks,
    os_key_event,
)

VK_F6 = 0x75
VK_FN = 1033  # HallJoy virtual Fn (Attack Shark 3123)
VK_OEM_3 = 0xC0  # US `
VK_OEM_5 = 0xDC  # US \

_OVERLAY_HALL_VKS = frozenset({VK_SPACE})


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


@dataclass
class _AftertouchStroke:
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
        dual_channel: bool = False,
        channel_high_rows: int = 1,
        mpe: bool = False,
        chord_slide_ms: int = 300,
        chord_slide_smooth_ms: int = 20,
        legato_glide_grace_ms: int = 100,
        legato_glide_finish_on_release: bool = True,
        freeze_cc_grace_ms: int = 30,
        freeze_cc_pickup_tolerance: int = 5,
        strum_fast_ms: int = 10,
        strum_slow_ms: int = 85,
        strum_auto_fret_grace_ms: int = 100,
        strum_silent_fret: bool = False,
        mpe_pb_range: float = 48.0,
        hall_analog: Any | None = None,
        hall_effect: dict | None = None,
        aftertouch: dict | None = None,
        scale_fun_keys: bool | None = None,
        space_pedal: dict | None = None,
        overlay_visible: bool = False,
        arm_chord_vk: object | None = None,
        start_armed: bool = True,
        bottom_rows_semitones: int = 2,
        transpose: int = 0,
        scale_light: dict | None = None,
        gui_raw_keyboard: bool = False,
        key_remaps: dict | None = None,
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
        self._vel_block: dict[str, Any] = dict(vel_block)
        self._continuous_deadzone = max(
            0.0, min(0.9, float(he.get("continuous_deadzone", 0.2)))
        )
        self._hall_vel_block = dict(vel_block)
        self._travel_curve = TravelCurve.from_dict(vel_block)
        self._strike_curve = HallStrikeConfig.from_dict(vel_block, hall=he)
        strike_block = he.get("strike") if isinstance(he.get("strike"), dict) else {}
        calib_block = (
            strike_block.get("calibration")
            if isinstance(strike_block.get("calibration"), dict)
            else {}
        )
        self._cal = StrikeCalibrationController(
            calib_block,
            on_persist=self._persist_strike_calibration,
        )
        self._strike_calibration = self._cal.calibration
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
        self._channel_at_enabled = bool(at.get("channel_at", False))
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
        self._aftertouch_start_pct = max(0, min(100, int(at.get("start_pct", 0))))
        self._aftertouch_end_pct = max(0, min(100, int(at.get("end_pct", 100))))
        if scale_fun_keys is None:
            self._scale_fun_keys = self.layout == "extended_janko"
        else:
            self._scale_fun_keys = bool(scale_fun_keys)
        self._hall_cc_bindings: list[_HallCcBinding] = []
        self._space_default_cc_binding = self._hall_cc_binding_from_config(
            space_pedal, VK_SPACE, 64, vel_block
        )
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
        self._space_pedal_enabled = bool(sp_cfg.get("enabled"))
        self._hall_pitch_bindings: list[_HallPitchBinding] = []
        self._hall_pitch_poll_order: list[_HallPitchBinding] = []
        self._lwin_down = False
        self._rwin_down = False
        self._key_remaps: dict[int, KeyRemap] = (
            default_key_remaps()
            if key_remaps is None
            else parse_key_remaps_config(key_remaps)
        )
        self._remapped_down_vks: set[int] = set()
        self._remap_cc_by_vk: dict[int, _HallCcBinding] = {}
        self._remap_pitch_by_vk: dict[int, _HallPitchBinding] = {}
        self._latched_fixed_vks: set[int] = set()
        self._latched_fixed_phys_down: set[tuple[int, int]] = set()
        self._remap_sustain_low = False
        self._remap_sustain_high = False
        self._chord_slide_vks: set[int] = set()
        self._chord_slide_down = False
        self._chord_slide_he_latched_vk: int | None = None
        self._legato_glide_vks: set[int] = set()
        self._legato_glide_down = False
        self._glide_he_latched_vk: int | None = None
        self._glide_he_reached_bottom = False
        self._glide_he_converge: list[ActiveGlide] = []
        self._glide_he_progress = 0.0
        self._glide_he_last_poll_s = 0.0
        self._glide_waiting: list[WaitingGlideVoice] = []
        self._active_glides: list[ActiveGlide] = []
        self._glide_pending: list[PendingGlideBranch] = []
        self._legato_glide_grace_ms = max(0, min(500, int(legato_glide_grace_ms)))
        self._legato_glide_finish_on_release = bool(legato_glide_finish_on_release)
        self._glide_overlap_grace_s = self._legato_glide_grace_ms / 1000.0
        self._glide_timer_running = False
        self._freeze_cc_vks: set[int] = set()
        self._freeze_cc_down = False
        self._freeze_cc_grace_ms = max(0, min(500, int(freeze_cc_grace_ms)))
        self._freeze_cc_pickup_tolerance = max(0, min(30, int(freeze_cc_pickup_tolerance)))
        self._strum_up_vks: set[int] = set()
        self._strum_down_vks: set[int] = set()
        self._strum_fret_vks: set[int] = set()
        self._strum_down_active: set[int] = set()
        self._strum_rearmed: set[int] = set()
        self._strum_fret_held: set[int] = set()
        self._strum_fret_rearmed: set[int] = set()
        self._strum_fret_toggled = False
        self._strum_fast_ms = max(1, min(200, int(strum_fast_ms)))
        self._strum_slow_ms = max(5, min(500, int(strum_slow_ms)))
        self._strum_auto_fret_grace_ms = max(
            0, min(500, int(strum_auto_fret_grace_ms))
        )
        self._strum_auto_fret_until = 0.0
        self._strum_silent_fret = bool(strum_silent_fret)
        self._chord_phys_held: dict[tuple[int, int], int] = {}
        self._fret_held_notes: dict[tuple[int, int], int] = {}
        self._strum_sounding_keys: set[tuple[int, int]] = set()
        self._strum_session: StrumSession | None = None
        self._strum_timer_running = False
        self._rebuild_remap_bindings()
        self._last_aftertouch: dict[tuple[int, int], int] = {}
        self._aftertouch_stroke: dict[tuple[int, int], _AftertouchStroke] = {}
        self._aftertouch_key_order: dict[int, list[tuple[int, int]]] = {}
        self._last_channel_aftertouch: dict[int, int] = {}
        self.on_status = on_status or (lambda _msg: None)
        self.debug = debug
        self._pitch = float(PITCH_CENTER)
        self._last_pitch = PITCH_CENTER

        self.enabled = bool(start_armed)
        self._gui_raw_keyboard = bool(gui_raw_keyboard)
        self._key_ingest_last: dict[tuple[int, bool], tuple[float, bool]] = {}
        self._high_row_octave_offset = 0
        self._lower_row_octave_offset = 0
        self._f_hold: dict[int, bool] = {vk: False for vk in range(VK_F1, VK_F12 + 1)}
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
        self._swallow_overlay_vk_up = False
        self._arm_chord_vk = parse_arm_chord_vk(arm_chord_vk)
        self._held_notes: dict[tuple[int, int], int] = {}  # (device, vk) -> sounding midi
        self._space = False
        self._space_devices: set[int] = set()
        self._transpose = max(-24, min(24, int(transpose)))
        self._octave: dict[int, int] = {}
        self._pedal_low = False
        self._pedal_high = False
        self._sustained: dict[tuple[int, int], int] = {}
        self._space_sustain_engaged = False
        self.dual_channel = bool(dual_channel)
        if not 0 <= channel_high_rows <= 15:
            raise ValueError("channel_high_rows must be 0-15")
        self.channel_high_rows = int(channel_high_rows)
        self.mpe = bool(mpe)
        # MPE assigns a member channel per note; Dual channel needs fixed row channels.
        if self.mpe:
            self.dual_channel = False
        self._mpe = MpeChannelAllocator()
        self._chord_slide_ms = max(50, min(2000, int(chord_slide_ms)))
        self._chord_slide_smooth_ms = max(0, min(100, int(chord_slide_smooth_ms)))
        self._mpe_pb_range = max(1.0, min(96.0, float(mpe_pb_range)))
        self._slide_session: MpeChordSlideSession | None = None
        self._converged_voices: dict[
            tuple[int, int], list[tuple[int, int, tuple[int, int]]]
        ] = {}
        self._voice_bend_st: dict[tuple[int, int], float] = {}
        self._whammy_bend_st: float = 0.0
        self._slide_alloc_seq = 0
        self._sync_midi_channel_list()
        self._raw = None
        self._last_toggle = 0.0
        # RLock: _low_level holds this across _handle_key (F9/F10 call nudge_transpose).
        self._lock = threading.RLock()
        self._config_io_lock = threading.Lock()
        self.overlay_visible = bool(overlay_visible)
        self._overlay_down: set[int] = set()
        sl = dict(scale_light or {})
        self.scale_light_enabled = bool(sl.get("enabled", False))
        self._manual_kb_rgb = bool(sl.get("manual_rgb", False))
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

        self._hook = None
        self._proc = LowLevelKeyboardProc(self._low_level)
        self._installed = False

    def _scale_fun_keys_active(self) -> bool:
        return self.enabled and self._scale_fun_keys

    def hall_poll_wait_ms(self) -> int | None:
        """Wake the message loop often enough for raw note-on/off (no added sleep)."""
        if not self._hall_enabled:
            return None
        return 1

    def message_loop_wait_ms(self) -> int | None:
        return self.hall_poll_wait_ms()

    def _hold_delta(self, left: bool, right: bool) -> int:
        return VelocityModel.hold_delta_from_modifiers(
            left, right, self._velocity_model.alt_hold
        )

    def _sample_hold_delta_for_vk(self, vk: int) -> int:
        if self._hall_reader_ready():
            return 0
        delta = 0
        if self._lalt or self._ralt:
            delta += self._hold_delta(self._lalt, self._ralt)
        for r_vk in self._remapped_down_vks:
            remap = self._key_remaps.get(r_vk)
            if remap is None or remap.action != "velocity_delta":
                continue
            if remap.target_rows == "top" and vk not in HIGH_ROW_VKS:
                continue
            if remap.target_rows == "bottom" and vk not in LOW_ROW_VKS:
                continue
            delta += int(remap.velocity_delta)
        return delta

    def _hall_reader_ready(self) -> bool:
        return (
            self._hall_enabled
            and self._hall_analog is not None
            and self._hall_analog.ready
        )

    def _arm_aftertouch_stroke(self, vk: int, key: tuple[int, int]) -> None:
        if not self._aftertouch_enabled or not self._hall_reader_ready():
            return
        _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            raw = self._aftertouch_raw_min
        stroke_peak = max(0, int(raw))
        scale = self._hall_analog.travel_scale_max()
        effective_floor = self._aftertouch_raw_min + self._aftertouch_deadzone_raw
        if self.mpe:
            press_ceiling = max(
                he_bottom_threshold(scale, effective_floor), effective_floor + 200
            )
        else:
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
        if self.mpe:
            raw_max = max(stroke.press_ceiling, effective_floor + 1)
        else:
            raw_max = max(
                stroke.press_ceiling,
                stroke.stroke_peak,
                effective_floor + 1,
            )
        base = cc127_from_raw_range(
            raw,
            raw_min,
            raw_max,
            self._aftertouch_curve,
            deadzone_raw=self._aftertouch_deadzone_raw,
        )
        if base <= 0:
            return 0
        t = base / 127.0
        lo = self._aftertouch_start_pct * 1.27
        hi = self._aftertouch_end_pct * 1.27
        return max(0, min(127, int(round(lo + t * (hi - lo)))))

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
        with self._lock:
            if self._config_ref is None or self._config_path is None:
                return
            snapshot = copy.deepcopy(self._config_ref)
            path = Path(self._config_path)
        try:
            from config_io import save_config

            with self._config_io_lock:
                save_config(path, snapshot)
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
        sl = self._config_ref.setdefault("scale_light", {})
        if isinstance(sl, dict):
            sl["manual_rgb"] = bool(self._manual_kb_rgb)
        self._config_ref["transpose"] = int(self._transpose)
        self._persist_config()

    def _persist_overlay_layout(self) -> None:
        if self._config_ref is None:
            return
        ov = self._config_ref.setdefault("overlay", {})
        ov["high_row_octave_offset"] = int(self._high_row_octave_offset)
        ov["lower_row_octave_offset"] = int(self._lower_row_octave_offset)
        self._persist_config()

    def _strike_midi_velocity(self, features: StrikeFeatures) -> int:
        return self._cal.midi_velocity(features)

    def _persist_strike_calibration(
        self, calibration: StrikeCalibration | None = None
    ) -> None:
        if self._config_ref is None:
            return
        cal = calibration or self._strike_calibration
        he = self._config_ref.setdefault("hall_effect", {})
        strike = he.setdefault("strike", {})
        strike["calibration"] = cal.to_dict()
        self._persist_config()

    def request_strike_calibration_capture(self, which: str) -> None:
        self._cal.request_capture(which)

    def set_strike_calibration_enabled(self, enabled: bool) -> None:
        self._cal.set_enabled(enabled)

    def set_strike_calibration_midi(self, *, midi_soft: int, midi_hard: int) -> None:
        self._cal.set_midi(midi_soft=midi_soft, midi_hard=midi_hard)

    def start_strike_calibration_sweep(self, *, n_bins: int = 12) -> None:
        self._cal.start_sweep(n_bins=n_bins)

    def finish_strike_calibration_sweep(self) -> str:
        return self._cal.finish_sweep()

    def start_strike_calibration_cluster(self) -> None:
        self._cal.start_cluster()

    def finish_strike_calibration_cluster(self) -> str:
        return self._cal.finish_cluster()

    def clear_strike_calibration_clusters(self) -> None:
        self._cal.clear_clusters()

    def bias_strike_calibration(self, direction: str) -> None:
        self._cal.bias(direction)

    def set_strike_calibration_knots(
        self, knots: Sequence[tuple[float, int]]
    ) -> None:
        self._cal.set_knots(knots)

    def cancel_strike_calibration_sweep(self) -> None:
        self._cal.cancel_sweep()

    def strike_calibration_sweep_samples(self) -> tuple[float, ...]:
        return self._cal.sweep_samples()

    def strike_calibration_sweep_active(self) -> bool:
        return self._cal.sweep_active

    def set_hall_actuation_raw(self, raw: int) -> None:
        from dataclasses import replace

        raw = max(1, min(4096, int(raw)))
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

    def set_channel_at_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._channel_at_enabled = bool(enabled)
        if self._config_ref is not None:
            at = self._config_ref.setdefault("aftertouch", {})
            at["channel_at"] = bool(enabled)
            self._persist_config()

    def set_chord_slide_ms(self, ms: int) -> None:
        val = max(50, min(2000, int(ms)))
        with self._lock:
            self._chord_slide_ms = val
        if self._config_ref is not None:
            self._config_ref["chord_slide_ms"] = val
            self._persist_config()

    def set_chord_slide_smooth_ms(self, ms: int) -> None:
        val = max(0, min(100, int(ms)))
        with self._lock:
            self._chord_slide_smooth_ms = val
        if self._config_ref is not None:
            self._config_ref["chord_slide_smooth_ms"] = val
            self._persist_config()

    def set_legato_glide_grace_ms(self, ms: int) -> None:
        val = max(0, min(500, int(ms)))
        with self._lock:
            self._legato_glide_grace_ms = val
            self._glide_overlap_grace_s = val / 1000.0
        if self._config_ref is not None:
            self._config_ref["legato_glide_grace_ms"] = val
            self._persist_config()

    def set_legato_glide_finish_on_release(self, enabled: bool) -> None:
        val = bool(enabled)
        with self._lock:
            self._legato_glide_finish_on_release = val
        if self._config_ref is not None:
            self._config_ref["legato_glide_finish_on_release"] = val
            self._persist_config()

    def set_freeze_cc_grace_ms(self, ms: int) -> None:
        val = max(0, min(500, int(ms)))
        with self._lock:
            self._freeze_cc_grace_ms = val
        if self._config_ref is not None:
            self._config_ref["freeze_cc_grace_ms"] = val
            self._persist_config()

    def set_freeze_cc_pickup_tolerance(self, tol: int) -> None:
        val = max(0, min(30, int(tol)))
        with self._lock:
            self._freeze_cc_pickup_tolerance = val
        if self._config_ref is not None:
            self._config_ref["freeze_cc_pickup_tolerance"] = val
            self._persist_config()

    def set_strum_fast_ms(self, ms: int) -> None:
        val = max(1, min(200, int(ms)))
        with self._lock:
            self._strum_fast_ms = val
        if self._config_ref is not None:
            self._config_ref["strum_fast_ms"] = val
            self._persist_config()

    def set_strum_slow_ms(self, ms: int) -> None:
        val = max(5, min(500, int(ms)))
        with self._lock:
            self._strum_slow_ms = val
        if self._config_ref is not None:
            self._config_ref["strum_slow_ms"] = val
            self._persist_config()

    def set_strum_auto_fret_grace_ms(self, ms: int) -> None:
        val = max(0, min(500, int(ms)))
        with self._lock:
            self._strum_auto_fret_grace_ms = val
            if val == 0:
                self._strum_auto_fret_until = 0.0
        if self._config_ref is not None:
            self._config_ref["strum_auto_fret_grace_ms"] = val
            self._persist_config()

    def set_strum_silent_fret(self, enabled: bool) -> None:
        val = bool(enabled)
        with self._lock:
            self._strum_silent_fret = val
        if self._config_ref is not None:
            self._config_ref["strum_silent_fret"] = val
            self._persist_config()

    def set_hall_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        with self._lock:
            self._hall_enabled = val
        if self._config_ref is not None:
            he = self._config_ref.setdefault("hall_effect", {})
            if isinstance(he, dict):
                he["enabled"] = val
            self._persist_config()
        self._emit_status()

    def set_non_he_velocity_settings(
        self,
        *,
        mode: str | None = None,
        baseline: int | None = None,
        sd: float | None = None,
        correlation: float | None = None,
    ) -> None:
        with self._lock:
            vm = self._velocity_model
            if mode is not None:
                m = str(mode).strip().lower()
                if m in ("fixed", "humanize"):
                    vm.mode = m
            if baseline is not None:
                lvl = clamp_velocity(baseline)
                vm.set_base_level(lvl)
                vm.fixed = FixedVelocity(default=lvl)
                vm.humanize = HumanizeVelocity(
                    mean=lvl,
                    sd=vm.humanize.sd,
                    correlation=vm.humanize.correlation,
                )
            if sd is not None:
                vm.humanize = HumanizeVelocity(
                    mean=vm.humanize.mean,
                    sd=max(0.0, min(60.0, float(sd))),
                    correlation=vm.humanize.correlation,
                )
            if correlation is not None:
                vm.humanize = HumanizeVelocity(
                    mean=vm.humanize.mean,
                    sd=vm.humanize.sd,
                    correlation=max(0.0, min(0.99, float(correlation))),
                )
            cur_mode = vm.mode
            cur_lvl = vm.level
            cur_sd = vm.humanize.sd
            cur_corr = vm.humanize.correlation
        if self._config_ref is not None:
            vel_cfg = self._config_ref.setdefault("velocity", {})
            if isinstance(vel_cfg, dict):
                vel_cfg["mode"] = cur_mode
                vel_cfg.setdefault("fixed", {})["default"] = cur_lvl
                hum = vel_cfg.setdefault("humanize", {})
                hum["mean"] = cur_lvl
                hum["sd"] = round(cur_sd, 2)
                hum["correlation"] = round(cur_corr, 2)
            self._persist_config()
        self._emit_status()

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

    def set_aftertouch_start_pct(self, pct: int) -> None:
        val = max(0, min(100, int(pct)))
        with self._lock:
            self._aftertouch_start_pct = val
        if self._config_ref is not None:
            at = self._config_ref.setdefault("aftertouch", {})
            at["start_pct"] = val
            self._persist_config()

    def set_aftertouch_end_pct(self, pct: int) -> None:
        val = max(0, min(100, int(pct)))
        with self._lock:
            self._aftertouch_end_pct = val
        if self._config_ref is not None:
            at = self._config_ref.setdefault("aftertouch", {})
            at["end_pct"] = val
            self._persist_config()

    def set_continuous_deadzone(self, deadzone: float) -> None:
        """Set deadzone for continuous MIDI controls (CC & pitch bend only)."""
        dz = max(0.0, min(0.9, float(deadzone)))
        vel_block = dict(self._hall_vel_block)
        new_curve = TravelCurve.from_dict({**vel_block, "deadzone": dz})
        with self._lock:
            self._continuous_deadzone = dz
            for b in self._hall_cc_bindings:
                b.curve = new_curve
            for b in self._hall_pitch_bindings:
                b.curve = TravelCurve.from_dict(
                    {**vel_block, "deadzone": dz, "curve": b.curve.curve}
                )
        if self._config_ref is not None:
            he = self._config_ref.setdefault("hall_effect", {})
            if isinstance(he, dict):
                he["continuous_deadzone"] = round(dz, 3)
            self._persist_config()

    def _release_remap_key_state(self, vk: int) -> None:
        self._remapped_down_vks.discard(vk)
        if vk in self._strum_down_active:
            self._on_strum_key_released(vk)
        self._strum_rearmed.discard(vk)
        self._strum_fret_held.discard(vk)
        self._strum_fret_rearmed.discard(vk)
        self._latched_fixed_vks.discard(vk)
        for key in [k for k in self._latched_fixed_phys_down if k[1] == vk]:
            self._latched_fixed_phys_down.discard(key)
        for key in [k for k in self._chord_phys_held if k[1] == vk]:
            self._chord_phys_held.pop(key, None)
        for key in [k for k in self._fret_held_notes if k[1] == vk]:
            self._fret_held_notes.pop(key, None)
        for key in [k for k in self._strum_sounding_keys if k[1] == vk]:
            self._strum_sounding_keys.discard(key)
        for key in [k for k in self._held_notes if k[1] == vk]:
            note = self._held_notes.pop(key)
            self._last_aftertouch.pop(key, None)
            self._aftertouch_stroke.pop(key, None)
            self._aftertouch_note_released(key[1], key[0])
            self._note_off_key(key, note, ignore_runtime_error=True)
        for key in [k for k in self._sustained if k[1] == vk]:
            note = self._sustained.pop(key)
            self._note_off_key(key, note, ignore_runtime_error=True)
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        if vk in self._remap_cc_by_vk:
            b = self._remap_cc_by_vk[vk]
            was_active = (
                b.down
                or b.last_value > 0
                or b.frozen_value is not None
                or b.toggle_on
            )
            b.toggle_on = False
            b.toggle_rearmed = True
            if was_active:
                b.down = False
                b.stroke_peak = 0
                b.press_ceiling = 0
                b.frozen_value = None
                b.freeze_until = 0.0
                b.freeze_armed_pickup = False
                try:
                    self._send_hall_cc_value(b, 0)
                except RuntimeError:
                    pass
                b.last_value = -1
        if vk in self._remap_pitch_by_vk:
            b_p = self._remap_pitch_by_vk[vk]
            if b_p.down or b_p.last_pitch != PITCH_CENTER:
                b_p.down = False
                b_p.stroke_peak = 0
                b_p.press_ceiling = 0
                try:
                    self._send_hall_pitch_center(b_p)
                except RuntimeError:
                    pass
                b_p.last_pitch = -1
        self._sync_remap_sustain()

    def _rebuild_remap_bindings(self) -> None:
        old_cc_ids = {id(b) for b in self._remap_cc_by_vk.values()}
        old_pb_ids = {id(b) for b in self._remap_pitch_by_vk.values()}
        if old_cc_ids:
            self._hall_cc_bindings = [b for b in self._hall_cc_bindings if id(b) not in old_cc_ids]
        if self._space_default_cc_binding is not None:
            self._hall_cc_bindings = [
                b for b in self._hall_cc_bindings if id(b) != id(self._space_default_cc_binding)
            ]
        if old_pb_ids:
            self._hall_pitch_bindings = [b for b in self._hall_pitch_bindings if id(b) not in old_pb_ids]
            self._hall_pitch_poll_order = [b for b in self._hall_pitch_poll_order if id(b) not in old_pb_ids]
        prev_toggle_state = {
            vk: (b.cc_num, b.mode, b.invert, b.toggle_on, b.last_value)
            for vk, b in self._remap_cc_by_vk.items()
            if b.mode == "toggle"
        }
        self._remap_cc_by_vk.clear()
        self._remap_pitch_by_vk.clear()
        self._chord_slide_vks.clear()
        self._chord_slide_down = False
        self._chord_slide_he_latched_vk = None
        self._legato_glide_vks.clear()
        self._legato_glide_down = False
        self._glide_he_latched_vk = None
        self._glide_he_reached_bottom = False
        self._freeze_cc_vks.clear()
        self._freeze_cc_down = False
        self._strum_up_vks.clear()
        self._strum_down_vks.clear()
        self._strum_fret_vks.clear()
        self._strum_down_active.clear()
        self._strum_auto_fret_until = 0.0
        self._strum_rearmed.clear()
        self._strum_fret_held.clear()
        self._strum_fret_rearmed.clear()
        vel_block = dict(self._hall_vel_block)
        curve = TravelCurve.from_dict({**vel_block, "deadzone": self._continuous_deadzone})
        dz_raw = max(0, self._hall_rest_raw + 6)
        for vk, remap in self._key_remaps.items():
            if remap.action == "cc" or (remap.action == "sustain" and remap.sustain_mode == "analog"):
                cc_num = 64 if remap.action == "sustain" else int(remap.cc)
                cc_curve = (
                    TravelCurve.from_dict(
                        {
                            **vel_block,
                            "deadzone": self._continuous_deadzone,
                            "curve": remap.curve,
                        }
                    )
                    if remap.action == "cc"
                    else curve
                )
                cc_mode = remap.cc_mode if remap.action == "cc" else "continuous"
                inv = bool(remap.invert) if remap.action == "cc" else False
                prev_tgl = prev_toggle_state.get(vk)
                keep_toggle = (
                    prev_tgl is not None
                    and cc_mode == "toggle"
                    and prev_tgl[0] == cc_num
                    and prev_tgl[1] == "toggle"
                    and prev_tgl[2] == inv
                )
                b = _HallCcBinding(
                    vk=vk,
                    cc_num=cc_num,
                    channel=remap.channel,
                    curve=cc_curve,
                    raw_min=self._hall_rest_raw,
                    deadzone_raw=dz_raw,
                    invert=inv,
                    is_remap_cc=(remap.action == "cc"),
                    mode=cc_mode,
                    toggle_on=prev_tgl[3] if keep_toggle else False,
                    last_value=prev_tgl[4] if keep_toggle else -1,
                )
                self._remap_cc_by_vk[vk] = b
                self._hall_cc_bindings.append(b)
            elif remap.action == "pitch_bend":
                pb_curve = TravelCurve.from_dict(
                    {
                        **vel_block,
                        "deadzone": self._continuous_deadzone,
                        "curve": remap.curve,
                    }
                )
                bp = _HallPitchBinding(
                    vk=vk,
                    channel=remap.channel,
                    curve=pb_curve,
                    raw_min=self._hall_rest_raw,
                    deadzone_raw=dz_raw,
                    semitones=float(remap.semitones_bend),
                    direction=-1 if remap.direction == "down" else 1,
                    fixed_bend=bool(remap.fixed_bend),
                )
                self._remap_pitch_by_vk[vk] = bp
                self._hall_pitch_bindings.append(bp)
                self._hall_pitch_poll_order.append(bp)
            elif remap.action == "chord_slide":
                self._chord_slide_vks.add(vk)
            elif remap.action == "legato_glide":
                self._legato_glide_vks.add(vk)
            elif remap.action == "freeze_cc":
                self._freeze_cc_vks.add(vk)
            elif remap.action == "strum_up":
                self._strum_up_vks.add(vk)
                if self._hall_analog is not None and self._hall_reader_ready():
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot >= 0 and raw <= self._effective_release_raw():
                        self._strum_rearmed.add(vk)
            elif remap.action == "strum_down":
                self._strum_down_vks.add(vk)
                if self._hall_analog is not None and self._hall_reader_ready():
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot >= 0 and raw <= self._effective_release_raw():
                        self._strum_rearmed.add(vk)
            elif remap.action == "strum_fret":
                self._strum_fret_vks.add(vk)
                if self._hall_analog is not None and self._hall_reader_ready():
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot >= 0 and raw <= self._effective_release_raw():
                        self._strum_fret_rearmed.add(vk)
        if not any(
            (r := self._key_remaps.get(fvk)) is not None and r.latch
            for fvk in self._strum_fret_vks
        ):
            self._strum_fret_toggled = False
        if self._space_default_cc_binding is not None and VK_SPACE not in self._key_remaps:
            self._hall_cc_bindings.append(self._space_default_cc_binding)
        elif self._space_default_cc_binding is not None:
            self._space_default_cc_binding.down = False
            self._space_default_cc_binding.stroke_peak = 0
            self._space_default_cc_binding.press_ceiling = 0
            self._space_default_cc_binding.last_value = -1
            self._space_cc_sustain_engaged = False
            self._space_sustain_engaged = False

    def _sync_remap_sustain(self) -> None:
        want_low = False
        want_high = False
        hall_ready = self._hall_reader_ready()
        for vk in self._remapped_down_vks:
            remap = self._key_remaps.get(vk)
            if remap is None or remap.action != "sustain":
                continue
            if remap.sustain_mode != "binary" and hall_ready:
                continue
            if remap.target_rows in ("both", "low"):
                want_low = True
            if remap.target_rows in ("both", "high"):
                want_high = True
        if want_low != self._remap_sustain_low:
            self._remap_sustain_low = want_low
            self._set_pedal(True, want_low)
        if want_high != self._remap_sustain_high:
            self._remap_sustain_high = want_high
            self._set_pedal(False, want_high)

    def _handle_remapped_key(self, vk: int, is_up: bool, device: int = 0) -> bool:
        remap = self._key_remaps.get(vk)
        if remap is None:
            return False
        if remap.action == "off":
            return True
        if remap.action == "fixed_pitch":
            if self._hall_uses_raw_note_on() and self._hall_key_has_sensor(vk):
                return self._handle_mapped_note(vk, is_up, device)
            return self._handle_note(vk, is_up, device, fixed_note=int(remap.note))
        if is_up:
            self._remapped_down_vks.discard(vk)
        else:
            self._remapped_down_vks.add(vk)
        if remap.action == "octave_shift" or remap.action == "velocity_delta":
            return True
        if remap.action == "velocity_set":
            if not is_up:
                self._velocity_model.set_base_level(remap.velocity)
                self._emit_status()
            return True
        if remap.action == "sustain":
            if remap.sustain_mode == "analog" and self._hall_reader_ready() and vk in self._remap_cc_by_vk:
                return self._handle_hall_cc(vk, is_up)
            self._sync_remap_sustain()
            return True
        if remap.action == "cc":
            b = self._remap_cc_by_vk.get(vk)
            if b is None:
                return True
            he_sensor = self._hall_reader_ready() and self._hall_key_has_sensor(vk)
            if b.mode == "toggle":
                if he_sensor:
                    if is_up and self._hall_analog is not None:
                        _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                        if slot < 0 or raw <= self._effective_release_raw():
                            b.toggle_rearmed = True
                            hall_binding_release(b, self._hall_analog)
                    return True
                if is_up:
                    b.down = False
                    return True
                if b.down:
                    return True
                b.down = True
                b.toggle_on = not b.toggle_on
                self._send_hall_cc_value(b, 127 if b.toggle_on else 0)
                return True
            if b.mode == "momentary":
                if he_sensor:
                    if is_up and b.down and self._hall_analog is not None:
                        _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                        if slot < 0 or raw < self._hall_actuation_raw:
                            hall_binding_release(b, self._hall_analog)
                            self._send_hall_cc_value(b, 0)
                    return True
                b.down = not is_up
                self._send_hall_cc_value(b, 0 if is_up else 127)
                return True
            if he_sensor:
                return self._handle_hall_cc(vk, is_up)
            self._send_hall_cc_value(b, 0 if is_up else 127)
            return True
        if remap.action == "chord_slide":
            if not (self._hall_uses_raw_note_on() and self._hall_reader_ready()):
                self._handle_chord_slide_binary(vk, is_up)
            return True
        if remap.action == "legato_glide":
            if not (self._hall_uses_raw_note_on() and self._hall_reader_ready()):
                self._handle_legato_glide_binary(vk, is_up)
            return True
        if remap.action == "freeze_cc":
            if not (self._hall_uses_raw_note_on() and self._hall_reader_ready()):
                self._handle_freeze_cc_binary(is_up)
            return True
        if remap.action in ("strum_up", "strum_down"):
            he_raw = self._hall_uses_raw_note_on() and self._hall_key_has_sensor(vk)
            if he_raw:
                if is_up and self._hall_analog is not None:
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot < 0 or raw <= self._effective_release_raw():
                        self._strum_rearmed.add(vk)
                        self._on_strum_key_released(vk)
                return True
            if is_up:
                self._on_strum_key_released(vk)
                return True
            if vk in self._strum_down_active:
                return True
            self._strum_down_active.add(vk)
            if self._hall_reader_ready() and self._hall_key_has_sensor(vk) and self._hall_analog is not None:
                features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
                vel = self._strike_midi_velocity(features)
            else:
                vel = self._velocity_model.sample(hold_delta=self._sample_hold_delta_for_vk(vk))
            self._trigger_strum(high_to_low=(remap.action == "strum_down"), vel=vel)
            return True
        if remap.action == "strum_fret":
            he_raw = self._hall_uses_raw_note_on() and self._hall_key_has_sensor(vk)
            if he_raw:
                if is_up and self._hall_analog is not None:
                    _t, raw, slot = self._hall_analog.read_travel_detail(vk)
                    if slot < 0 or raw <= self._effective_release_raw():
                        self._strum_fret_rearmed.add(vk)
                        self._strum_fret_held.discard(vk)
                return True
            if is_up:
                if not remap.latch:
                    self._strum_fret_held.discard(vk)
                return True
            if remap.latch:
                if vk not in self._strum_fret_held:
                    self._strum_fret_held.add(vk)
                    self._strum_fret_toggled = not self._strum_fret_toggled
            else:
                self._strum_fret_held.add(vk)
            return True
        if remap.action == "pitch_bend":
            if self._hall_reader_ready() and vk in self._remap_pitch_by_vk:
                return self._handle_hall_pitch(vk, is_up)
            self._handle_binary_pitch_bend(vk, is_up)
            return True
        return True

    def _release_converged_voices(
        self, key: tuple[int, int], *, ignore_runtime_error: bool = False
    ) -> None:
        extras = self._converged_voices.pop(key, ())
        for note, ch, alloc_key in extras:
            self._voice_bend_st.pop(alloc_key, None)
            try:
                self.midi.note_off(note, channel=ch)
                if self.mpe:
                    self.midi.pitch_bend(8192, ch)
                    if self._mpe.release(alloc_key) is not None:
                        self.midi.channel_aftertouch(0, ch)
                if self.debug:
                    self.on_status(f"  converged-off {note} ch={ch}")
            except RuntimeError:
                if self.mpe:
                    self._mpe.release(alloc_key)
                if not ignore_runtime_error:
                    raise

    def _abort_legato_glide_silence(self) -> None:
        self._legato_glide_down = False
        self._glide_he_latched_vk = None
        self._glide_he_reached_bottom = False
        self._glide_he_progress = 0.0
        self._glide_he_last_poll_s = 0.0
        self._glide_pending.clear()
        for w in self._glide_waiting:
            self._note_off_key(w.alloc_key, w.sounding_note, ignore_runtime_error=True)
        self._glide_waiting.clear()
        for g in self._active_glides:
            self._note_off_key(g.alloc_key, g.sounding_note, ignore_runtime_error=True)
        self._active_glides.clear()
        for g in self._glide_he_converge:
            self._note_off_key(g.alloc_key, g.sounding_note, ignore_runtime_error=True)
        self._glide_he_converge.clear()

    def _ensure_glide_timer(self) -> None:
        if not self._glide_timer_running and (self._active_glides or self._glide_pending):
            self._glide_timer_running = True
            threading.Thread(target=self._run_glide_timer, daemon=True).start()

    def _run_glide_timer(self) -> None:
        while True:
            time.sleep(1.0 / 120.0)
            with self._lock:
                if not self._step_active_glides(time.monotonic()):
                    self._glide_timer_running = False
                    break

    def _step_active_glides(self, now: float) -> bool:
        if self._glide_pending and self._legato_glide_down:
            still_pending: list[PendingGlideBranch] = []
            expired: list[PendingGlideBranch] = []
            for p in self._glide_pending:
                if now >= p.deadline:
                    expired.append(p)
                else:
                    still_pending.append(p)
            self._glide_pending = still_pending
            for p in expired:
                self._start_legato_glide_for_key(p.key[1], p.key[0], p.note, p.vel, now=now)
        if not self._active_glides:
            return bool(self._glide_pending)
        remaining: list[ActiveGlide] = []
        finished: list[ActiveGlide] = []
        for g in self._active_glides:
            t, bend_st = g.bend_at(now)
            pb = semitones_to_pb(bend_st, self._mpe_pb_range)
            if pb != g.last_pb:
                self.midi.pitch_bend(pb, g.channel)
                g.last_pb = pb
            self._voice_bend_st[g.alloc_key] = bend_st
            if t >= 1.0:
                finished.append(g)
            else:
                remaining.append(g)
        self._active_glides = remaining
        for g in finished:
            if g.is_converged:
                target_still_held = g.target_key in self._held_notes or any(
                    rem.target_key == g.target_key and not rem.is_converged
                    for rem in self._active_glides
                )
                if target_still_held:
                    self._converged_voices.setdefault(g.target_key, []).append(
                        (g.sounding_note, g.channel, g.alloc_key)
                    )
                else:
                    self._note_off_key(g.alloc_key, g.sounding_note, ignore_runtime_error=True)
            elif g.released_early:
                vk = g.target_key[1]
                alloc_key = self._next_slide_alloc_key(vk)
                self._mpe.reassign(g.alloc_key, alloc_key)
                self._voice_bend_st.pop(g.alloc_key, None)
                self._voice_bend_st[alloc_key] = g.end_bend_st
                w = WaitingGlideVoice(
                    alloc_key=alloc_key,
                    sounding_note=g.sounding_note,
                    channel=g.channel,
                    bend_st=g.end_bend_st,
                )
                if self._legato_glide_down:
                    self._glide_waiting.append(w)
                    self._flush_pending_legato_glides(now)
                else:
                    held_targets = self._glide_held_targets()
                    if held_targets:
                        self._active_glides.extend(
                            self._build_glide_converge_voices_for([w], held_targets, now)
                        )
                    elif self._space_midi_sustain_active() or self._chord_slide_down:
                        self._sustained[alloc_key] = g.sounding_note
                    else:
                        self._note_off_key(alloc_key, g.sounding_note, ignore_runtime_error=True)
            else:
                self._held_notes[g.target_key] = g.sounding_note
                if self._hall_analog is not None and self._hall_enabled:
                    self._hall_analog.set_key_pressed(g.target_key[1], True)
                self._arm_aftertouch_stroke(g.target_key[1], g.target_key)
                self._aftertouch_register_note_on(g.target_key[1], g.target_key[0])
        return bool(self._active_glides or self._glide_pending)

    def _binary_group_edge(
        self, vks: set[int], currently_down: bool, is_up: bool
    ) -> tuple[bool, bool, bool]:
        """Return ``(new_down, just_pressed, just_released)`` for a binary remap key group."""
        if not is_up:
            return True, (not currently_down), False
        if not (self._remapped_down_vks & vks):
            return False, False, currently_down
        return currently_down, False, False

    def _he_switch_actuated_vk(self, vks: set[int], threshold_raw: int) -> int | None:
        """Return the first VK in ``vks`` whose HE raw reading is >= ``threshold_raw``."""
        assert self._hall_analog is not None
        for vk in vks:
            _t, raw, slot = self._hall_analog.read_travel_detail(vk)
            if slot >= 0 and raw >= threshold_raw:
                return vk
        return None

    def _handle_legato_glide_binary(self, vk: int, is_up: bool) -> None:
        if not self.mpe:
            return
        new_down, _pressed, released = self._binary_group_edge(
            self._legato_glide_vks, self._legato_glide_down, is_up
        )
        self._legato_glide_down = new_down
        if released:
            self._on_legato_glide_released()

    def _glide_held_targets(self) -> list[tuple[tuple[int, int], float]]:
        held_targets: list[tuple[tuple[int, int], float]] = [
            (k, float(n) + self._voice_bend_st.get(k, 0.0))
            for k, n in self._held_notes.items()
        ]
        for g in self._active_glides:
            if not g.is_converged:
                held_targets.append((g.target_key, float(g.sounding_note) + g.end_bend_st))
        return held_targets

    def _build_glide_converge_voices_for(
        self,
        waiting: list[WaitingGlideVoice],
        held_targets: list[tuple[tuple[int, int], float]],
        now: float,
    ) -> list[ActiveGlide]:
        dur = self._chord_slide_ms / 1000.0
        out: list[ActiveGlide] = []
        for w in waiting:
            best_key, best_eff = min(
                held_targets,
                key=lambda item: abs(w.effective_note - item[1]),
            )
            end_bend = float(best_eff) - float(w.sounding_note)
            pb = semitones_to_pb(w.bend_st, self._mpe_pb_range)
            out.append(
                ActiveGlide(
                    target_key=best_key,
                    alloc_key=w.alloc_key,
                    sounding_note=w.sounding_note,
                    channel=w.channel,
                    start_bend_st=w.bend_st,
                    end_bend_st=end_bend,
                    t0=now,
                    duration_s=dur,
                    last_pb=pb,
                    is_converged=True,
                )
            )
            self._voice_bend_st[w.alloc_key] = w.bend_st
        return out

    def _build_glide_converge_voices(
        self, held_targets: list[tuple[tuple[int, int], float]], now: float
    ) -> list[ActiveGlide]:
        out = self._build_glide_converge_voices_for(self._glide_waiting, held_targets, now)
        self._glide_waiting.clear()
        return out

    def _apply_glide_he_converge_progress(self, t: float) -> None:
        self._glide_he_progress = max(0.0, min(1.0, float(t)))
        for g in self._glide_he_converge:
            bend_st = g.start_bend_st + self._glide_he_progress * (
                g.end_bend_st - g.start_bend_st
            )
            pb = semitones_to_pb(bend_st, self._mpe_pb_range)
            if pb != g.last_pb:
                self.midi.pitch_bend(pb, g.channel)
                g.last_pb = pb
            self._voice_bend_st[g.alloc_key] = bend_st

    def _finish_glide_he_converge(self) -> None:
        for g in self._glide_he_converge:
            target_still_held = g.target_key in self._held_notes or any(
                rem.target_key == g.target_key and not rem.is_converged
                for rem in self._active_glides
            )
            if target_still_held:
                self._converged_voices.setdefault(g.target_key, []).append(
                    (g.sounding_note, g.channel, g.alloc_key)
                )
            else:
                self._note_off_key(g.alloc_key, g.sounding_note, ignore_runtime_error=True)
        self._glide_he_converge.clear()
        self._glide_he_progress = 0.0
        self._glide_he_last_poll_s = 0.0

    def _pull_glide_he_converge_back_to_waiting(self) -> None:
        self._apply_glide_he_converge_progress(0.0)
        for g in self._glide_he_converge:
            self._glide_waiting.append(
                WaitingGlideVoice(
                    alloc_key=g.alloc_key,
                    sounding_note=g.sounding_note,
                    channel=g.channel,
                    bend_st=g.start_bend_st,
                )
            )
        self._glide_he_converge.clear()
        self._glide_he_progress = 0.0
        self._glide_he_last_poll_s = 0.0

    def _poll_legato_glide_he(self) -> None:
        if not self.mpe or not self._legato_glide_vks or not self._hall_reader_ready():
            return
        assert self._hall_analog is not None
        rel = self._effective_release_raw()
        scale = self._hall_analog.travel_scale_max()
        bottom = he_bottom_threshold(scale, rel)
        if not self._legato_glide_down:
            vk = self._he_switch_actuated_vk(self._legato_glide_vks, self._hall_actuation_raw)
            if vk is not None:
                self._legato_glide_down = True
                self._glide_he_latched_vk = vk
                _t, raw, _slot = self._hall_analog.read_travel_detail(vk)
                self._glide_he_reached_bottom = raw >= bottom
                self._glide_he_progress = 0.0
                self._glide_he_last_poll_s = 0.0
            return
        vk = self._glide_he_latched_vk
        if vk is None or vk not in self._legato_glide_vks:
            self._legato_glide_down = False
            self._glide_he_latched_vk = None
            self._glide_he_reached_bottom = False
            self._finish_glide_he_converge()
            self._on_legato_glide_released()
            return
        _t, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            self._legato_glide_down = False
            self._glide_he_latched_vk = None
            self._glide_he_reached_bottom = False
            self._finish_glide_he_converge()
            self._on_legato_glide_released()
            return
        now = time.monotonic()
        if raw >= bottom:
            self._glide_he_reached_bottom = True
            if self._glide_he_converge:
                self._pull_glide_he_converge_back_to_waiting()
            return
        if self._glide_he_reached_bottom:
            if not self._glide_he_converge and self._glide_waiting:
                held_targets = self._glide_held_targets()
                if held_targets:
                    self._glide_he_converge = self._build_glide_converge_voices(held_targets, now)
                    self._glide_he_progress = 0.0
                    self._glide_he_last_poll_s = now
            if self._glide_he_converge:
                raw_t = he_slide_progress(raw, bottom, rel)
                dt_s = 0.0 if self._glide_he_last_poll_s <= 0.0 else max(0.0, now - self._glide_he_last_poll_s)
                self._glide_he_last_poll_s = now
                t = smooth_slide_progress(
                    self._glide_he_progress, raw_t, dt_s, self._chord_slide_smooth_ms
                )
                self._apply_glide_he_converge_progress(t)
                if raw <= rel and t >= 0.999:
                    self._legato_glide_down = False
                    self._glide_he_latched_vk = None
                    self._glide_he_reached_bottom = False
                    self._finish_glide_he_converge()
                    self._on_legato_glide_released()
                return
        if raw <= rel:
            self._legato_glide_down = False
            self._glide_he_latched_vk = None
            self._glide_he_reached_bottom = False
            self._on_legato_glide_released()

    def _on_legato_glide_released(self) -> None:
        if self._glide_pending:
            pending = list(self._glide_pending)
            self._glide_pending.clear()
            for p in pending:
                self._emit_new_note_on(p.key[1], p.key[0], p.note, p.vel)
        if not self._glide_waiting:
            return
        now = time.monotonic()
        held_targets = self._glide_held_targets()
        if held_targets:
            self._active_glides.extend(self._build_glide_converge_voices(held_targets, now))
            self._ensure_glide_timer()
            if self.debug:
                self.on_status(f"  glide-release converge count={len(held_targets)}")
        elif self._space_midi_sustain_active() or self._chord_slide_down:
            for w in self._glide_waiting:
                self._sustained[w.alloc_key] = w.sounding_note
                self._voice_bend_st[w.alloc_key] = w.bend_st
            self._glide_waiting.clear()
        else:
            for w in self._glide_waiting:
                self._note_off_key(w.alloc_key, w.sounding_note, ignore_runtime_error=True)
                if self.debug:
                    self.on_status(f"  glide-off {w.sounding_note} ch={w.channel}")
            self._glide_waiting.clear()

    def _start_legato_glide_for_key(
        self, vk: int, device: int, note: int, vel: int, *, now: float | None = None
    ) -> bool:
        key = (device, vk)
        if now is None:
            now = time.monotonic()
        dur = self._chord_slide_ms / 1000.0
        if not self._glide_waiting and self._sustained:
            best_skey = min(
                self._sustained,
                key=lambda sk: abs(
                    (float(self._sustained[sk]) + self._voice_bend_st.get(sk, 0.0))
                    - float(note)
                ),
            )
            snote = self._sustained.pop(best_skey)
            sch = self._channel_for_key(best_skey)
            sbend = self._voice_bend_st.pop(best_skey, 0.0)
            s_alloc = self._next_slide_alloc_key(best_skey[1])
            self._mpe.reassign(best_skey, s_alloc)
            self._glide_waiting.append(
                WaitingGlideVoice(
                    alloc_key=s_alloc,
                    sounding_note=snote,
                    channel=sch,
                    bend_st=sbend,
                )
            )
        idx = pick_closest_waiting_voice(self._glide_waiting, note)
        if idx is not None:
            w = self._glide_waiting.pop(idx)
            self._mpe.reassign(w.alloc_key, key)
            start_bend = float(w.bend_st)
            end_bend = float(note - w.sounding_note)
            pb = semitones_to_pb(start_bend, self._mpe_pb_range)
            self._active_glides.append(
                ActiveGlide(
                    target_key=key,
                    alloc_key=key,
                    sounding_note=w.sounding_note,
                    channel=w.channel,
                    start_bend_st=start_bend,
                    end_bend_st=end_bend,
                    t0=now,
                    duration_s=dur,
                    last_pb=pb,
                    is_converged=False,
                )
            )
            self._voice_bend_st[key] = start_bend
            self._ensure_glide_timer()
            if self.debug:
                self.on_status(
                    f"  glide-reuse vk=0x{vk:02x} note={note} ch={w.channel} "
                    f"bend={start_bend:+.1f}->{end_bend:+.1f}"
                )
            return True
        pitches: list[float] = [
            float(n) + self._voice_bend_st.get(k, 0.0)
            for k, n in self._held_notes.items()
        ]
        for g in self._active_glides:
            if not g.is_converged:
                _, b = g.bend_at(now)
                pitches.append(float(g.sounding_note) + b)
        highest = highest_sounding_pitch(pitches)
        if highest is None:
            return False
        ch, evicted = self._mpe.allocate(key)
        if evicted is not None:
            old_note = self._held_notes.pop(evicted, None)
            if old_note is not None:
                self.midi.note_off(old_note, channel=ch)
            old_sus = self._sustained.pop(evicted, None)
            if old_sus is not None:
                self.midi.note_off(old_sus, channel=ch)
        start_bend = float(highest) - float(note)
        pb = semitones_to_pb(start_bend, self._mpe_pb_range)
        self.midi.pitch_bend(pb, ch)
        self.midi.note_on(note, vel, channel=ch)
        self._voice_bend_st[key] = start_bend
        self._active_glides.append(
            ActiveGlide(
                target_key=key,
                alloc_key=key,
                sounding_note=note,
                channel=ch,
                start_bend_st=start_bend,
                end_bend_st=0.0,
                t0=now,
                duration_s=dur,
                last_pb=pb,
                is_converged=False,
            )
        )
        self._ensure_glide_timer()
        if self.debug:
            self.on_status(
                f"  glide-branch vk=0x{vk:02x} note={note} ch={ch} from={highest:.1f}"
            )
        return True

    def _flush_pending_legato_glides(self, now: float) -> None:
        while self._glide_waiting and self._glide_pending:
            p = self._glide_pending.pop(0)
            self._start_legato_glide_for_key(p.key[1], p.key[0], p.note, p.vel, now=now)

    def _try_legato_glide_note_on(
        self, vk: int, device: int, note: int, vel: int
    ) -> bool:
        if not self.mpe or not self._legato_glide_down or self._is_fixed_pitch_vk(vk):
            return False
        key = (device, vk)
        for g in self._active_glides:
            if g.target_key == key and not g.is_converged and g.released_early:
                g.released_early = False
                return True
        if key in self._sustained:
            self._note_off_key(key, self._sustained.pop(key), ignore_runtime_error=True)
        now = time.monotonic()
        if self._glide_waiting or any(
            not self._is_fixed_pitch_vk(k[1]) for k in self._sustained
        ):
            return self._start_legato_glide_for_key(vk, device, note, vel, now=now)
        has_sounding = any(
            not self._is_fixed_pitch_vk(k[1]) for k in self._held_notes
        ) or any(
            not g.is_converged for g in self._active_glides
        )
        if not has_sounding:
            return False
        self._glide_pending = [p for p in self._glide_pending if p.key != key]
        self._glide_pending.append(
            PendingGlideBranch(
                key=key,
                note=note,
                vel=vel,
                deadline=now + self._glide_overlap_grace_s,
            )
        )
        self._ensure_glide_timer()
        return True

    def _try_legato_glide_note_off(self, vk: int, device: int) -> bool:
        if not self.mpe or self._is_fixed_pitch_vk(vk):
            return False
        key = (device, vk)
        now = time.monotonic()
        if any(p.key == key for p in self._glide_pending):
            self._glide_pending = [p for p in self._glide_pending if p.key != key]
            return True
        if self._legato_glide_down:
            matched = [g for g in self._active_glides if g.target_key == key]
            if matched:
                if self._legato_glide_finish_on_release:
                    for g in matched:
                        if not g.is_converged:
                            g.released_early = True
                    return True
                self._active_glides = [g for g in self._active_glides if g.target_key != key]
                for g in matched:
                    _, bend_st = g.bend_at(now)
                    alloc_key = self._next_slide_alloc_key(vk)
                    self._mpe.reassign(g.alloc_key, alloc_key)
                    self._voice_bend_st.pop(g.alloc_key, None)
                    self._glide_waiting.append(
                        WaitingGlideVoice(
                            alloc_key=alloc_key,
                            sounding_note=g.sounding_note,
                            channel=g.channel,
                            bend_st=bend_st,
                        )
                    )
                    if self.debug:
                        self.on_status(
                            f"  glide-wait vk=0x{vk:02x} ch={g.channel} waiting={len(self._glide_waiting)}"
                        )
                self._flush_pending_legato_glides(now)
                return True
            if key in self._held_notes:
                note = self._held_notes.pop(key)
                self._last_aftertouch.pop(key, None)
                self._aftertouch_stroke.pop(key, None)
                self._aftertouch_note_released(vk, device)
                ch = self._channel_for_key(key)
                bend_st = self._voice_bend_st.pop(key, 0.0)
                alloc_key = self._next_slide_alloc_key(vk)
                self._mpe.reassign(key, alloc_key)
                self._glide_waiting.append(
                    WaitingGlideVoice(
                        alloc_key=alloc_key,
                        sounding_note=note,
                        channel=ch,
                        bend_st=bend_st,
                    )
                )
                for conv_note, conv_ch, conv_alloc_key in self._converged_voices.pop(key, []):
                    conv_bend = self._voice_bend_st.pop(conv_alloc_key, 0.0)
                    self._glide_waiting.append(
                        WaitingGlideVoice(
                            alloc_key=conv_alloc_key,
                            sounding_note=conv_note,
                            channel=conv_ch,
                            bend_st=conv_bend,
                        )
                    )
                if self.debug:
                    self.on_status(
                        f"  glide-wait vk=0x{vk:02x} ch={ch} waiting={len(self._glide_waiting)}"
                    )
                self._flush_pending_legato_glides(now)
                return True
            return False
        matched = [g for g in self._active_glides if g.target_key == key]
        if matched:
            if self._legato_glide_finish_on_release:
                for g in matched:
                    if not g.is_converged:
                        g.released_early = True
                return True
            self._active_glides = [g for g in self._active_glides if g.target_key != key]
            for g in matched:
                if not g.is_converged and self._pedal_for_vk(vk):
                    self._sustained[g.alloc_key] = g.sounding_note
                else:
                    self._note_off_key(g.alloc_key, g.sounding_note, ignore_runtime_error=True)
            return True
        return False

    def _abort_chord_slide_silence(self) -> None:
        sess = self._slide_session
        self._slide_session = None
        if sess is None:
            return
        if sess.voices:
            for v in sess.voices:
                if v.released:
                    continue
                try:
                    self.midi.note_off(v.sounding_note, channel=v.channel)
                    self.midi.pitch_bend(8192, v.channel)
                    if self._mpe.release(v.alloc_key) is not None:
                        self.midi.channel_aftertouch(0, v.channel)
                except RuntimeError:
                    self._mpe.release(v.alloc_key)
        else:
            for o in sess.origin:
                try:
                    self.midi.note_off(o.note, channel=o.channel)
                    self.midi.pitch_bend(8192, o.channel)
                    if self._mpe.release(o.key) is not None:
                        self.midi.channel_aftertouch(0, o.channel)
                except RuntimeError:
                    self._mpe.release(o.key)

    def _next_slide_alloc_key(self, vk: int) -> tuple[int, int]:
        self._slide_alloc_seq += 1
        return (-2000 - self._slide_alloc_seq, int(vk))

    def _alloc_slide_branch_channel(
        self, target_key: tuple[int, int], _index: int
    ) -> tuple[int, tuple[int, int]]:
        alloc_key = self._next_slide_alloc_key(target_key[1])
        ch, evicted = self._mpe.allocate(alloc_key)
        if evicted is not None:
            old_note = self._held_notes.pop(evicted, None)
            if old_note is not None:
                self.midi.note_off(old_note, channel=ch)
            old_sus = self._sustained.pop(evicted, None)
            if old_sus is not None:
                self.midi.note_off(old_sus, channel=ch)
        return ch, alloc_key

    def _start_chord_slide_session(self) -> None:
        sess = self._slide_session
        if sess is None or sess.started or not sess.targets:
            return
        voices = build_slide_voices(
            sess.origin,
            list(sess.targets.values()),
            self._alloc_slide_branch_channel,
        )
        sess.voices = voices
        sess.started = True
        if self.debug:
            self.on_status(
                f"  slide-start origin={[(o.note, o.channel, round(o.current_bend_st, 2)) for o in sess.origin]} "
                f"targets={[t.note for t in sess.targets.values()]}"
            )
        for v in voices:
            if v.is_branch:
                pb = semitones_to_pb(v.start_bend_st, self._mpe_pb_range)
                self.midi.channel_aftertouch(0, v.channel)
                self.midi.pitch_bend(pb, v.channel)
                v.last_pb = pb
                t_obj = sess.targets.get(v.target_key)
                vel = t_obj.velocity if t_obj is not None else 80
                self.midi.note_on(v.sounding_note, vel, v.channel)

    def _apply_chord_slide_progress(self, t: float) -> None:
        sess = self._slide_session
        if sess is None or not sess.started:
            return
        clamped = max(0.0, min(1.0, float(t)))
        sess.progress = clamped
        for v in sess.voices:
            if v.released:
                continue
            pb = semitones_to_pb(v.bend_at(clamped), self._mpe_pb_range)
            if pb != v.last_pb:
                self.midi.pitch_bend(pb, v.channel)
                v.last_pb = pb

    def _finish_chord_slide_session(self, *, progress: float = 1.0) -> None:
        sess = self._slide_session
        self._slide_session = None
        if sess is None:
            return
        clamped = max(0.0, min(1.0, float(progress)))
        if self.debug:
            self.on_status(
                f"  slide-finish progress={clamped:.2f} voices={[(v.sounding_note, v.channel, round(v.bend_at(clamped), 2), v.released) for v in sess.voices]}"
            )
        for v in sess.voices:
            if v.released:
                continue
            bend_st = v.bend_at(clamped)
            pb = semitones_to_pb(bend_st, self._mpe_pb_range)
            if pb != v.last_pb:
                self.midi.pitch_bend(pb, v.channel)
                v.last_pb = pb
            t_obj = sess.targets.get(v.target_key)
            held = bool(t_obj is not None and t_obj.held)
            sustained = (
                not held
                and self._sustain_active_for_vk(v.target_key[1], v.target_key[0])
            )
            if not held and not sustained:
                self.midi.note_off(v.sounding_note, channel=v.channel)
                self.midi.pitch_bend(8192, v.channel)
                self._voice_bend_st.pop(v.alloc_key, None)
                if self._mpe.release(v.alloc_key) is not None:
                    self.midi.channel_aftertouch(0, v.channel)
                continue
            dest = self._held_notes if held else self._sustained
            if (
                v.target_key not in dest
                and v.target_key not in self._held_notes
                and v.target_key not in self._sustained
                and self._mpe.channel_for(v.target_key) is None
            ):
                self._mpe.reassign(v.alloc_key, v.target_key)
                dest[v.target_key] = v.sounding_note
                if abs(bend_st) > 1e-6:
                    self._voice_bend_st[v.target_key] = bend_st
                else:
                    self._voice_bend_st.pop(v.target_key, None)
                if held:
                    self._arm_aftertouch_stroke(v.target_key[1], v.target_key)
            else:
                self._converged_voices.setdefault(v.target_key, []).append(
                    (v.sounding_note, v.channel, v.alloc_key)
                )
                if abs(bend_st) > 1e-6:
                    self._voice_bend_st[v.alloc_key] = bend_st
                else:
                    self._voice_bend_st.pop(v.alloc_key, None)

    def _run_timed_chord_slide(self, sess: MpeChordSlideSession) -> None:
        while True:
            time.sleep(1.0 / 120.0)
            with self._lock:
                if self._slide_session is not sess or not sess.timed_active:
                    return
                elapsed = time.monotonic() - sess.timed_t0
                t = min(1.0, elapsed / max(0.01, sess.timed_duration_s))
                self._apply_chord_slide_progress(t)
                if t >= 1.0:
                    sess.timed_active = False
                    self._finish_chord_slide_session()
                    return

    def _handle_chord_slide_binary(self, vk: int, is_up: bool) -> None:
        if not is_up:
            if self.mpe:
                sess = self._slide_session
                if sess is not None and sess.timed_active:
                    sess.timed_active = False
                    self._finish_chord_slide_session(progress=sess.progress)
                self._chord_slide_down = True
            return
        if not (self._remapped_down_vks & self._chord_slide_vks):
            self._chord_slide_down = False
        sess = self._slide_session
        if sess is not None and sess.targets and not sess.started:
            self._start_chord_slide_session()
            sess.timed_active = True
            sess.timed_t0 = time.monotonic()
            threading.Thread(
                target=self._run_timed_chord_slide, args=(sess,), daemon=True
            ).start()
        elif sess is None:
            self._flush_sustained_without_active_pedal()

    def _poll_chord_slide_he(self) -> None:
        if not self.mpe or not self._chord_slide_vks or not self._hall_reader_ready():
            return
        scale = self._hall_analog.travel_scale_max()
        rel = self._effective_release_raw()
        bot = he_bottom_threshold(scale, rel)
        if not self._chord_slide_down and (
            self._slide_session is None or not self._slide_session.started
        ):
            vk = self._he_switch_actuated_vk(self._chord_slide_vks, bot)
            if vk is not None:
                self._chord_slide_down = True
                self._chord_slide_he_latched_vk = vk
            return
        vk = self._chord_slide_he_latched_vk
        if vk is None or vk not in self._chord_slide_vks:
            self._chord_slide_down = False
            self._chord_slide_he_latched_vk = None
            return
        _t, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            return
        raw_t = he_slide_progress(raw, bot, rel)
        sess = self._slide_session
        if sess is not None:
            if not sess.started and raw_t > 0.0 and sess.targets:
                self._start_chord_slide_session()
            if sess.started:
                if raw_t >= 1.0:
                    self._chord_slide_down = False
                now = time.monotonic()
                dt_s = (
                    0.005
                    if sess.last_he_poll_s <= 0.0
                    else max(0.0005, min(0.05, now - sess.last_he_poll_s))
                )
                sess.last_he_poll_s = now
                t = smooth_slide_progress(
                    sess.progress, raw_t, dt_s, self._chord_slide_smooth_ms
                )
                self._apply_chord_slide_progress(t)
                if t >= 1.0 or (
                    raw_t >= 1.0 and all(v.released for v in sess.voices)
                ):
                    self._chord_slide_down = False
                    self._chord_slide_he_latched_vk = None
                    self._finish_chord_slide_session()
                    self._flush_sustained_without_active_pedal()
        elif raw <= rel:
            self._chord_slide_down = False
            self._chord_slide_he_latched_vk = None
            self._flush_sustained_without_active_pedal()

    def _try_chord_slide_target_note_on(
        self, vk: int, device: int, note: int, vel: int
    ) -> bool:
        if not self.mpe or not self._chord_slide_down or self._is_fixed_pitch_vk(vk):
            return False
        if self._slide_session is None:
            if (
                not any(not self._is_fixed_pitch_vk(k[1]) for k in self._held_notes)
                and not any(not self._is_fixed_pitch_vk(k[1]) for k in self._sustained)
                and not self._glide_waiting
                and not self._active_glides
                and not self._glide_he_converge
            ):
                return False
            origin: list[OriginVoice] = []
            seeded_targets: dict[tuple[int, int], TargetKey] = {}

            def _capture_source(
                source: dict[tuple[int, int], int], *, seed_target: bool
            ) -> None:
                for okey, onote in list(source.items()):
                    if self._is_fixed_pitch_vk(okey[1]):
                        continue
                    och = self._channel_for_key(okey)
                    source.pop(okey, None)
                    obend = self._voice_bend_st.pop(okey, 0.0)
                    slide_key = self._next_slide_alloc_key(okey[1])
                    self._mpe.reassign(okey, slide_key)
                    origin.append(
                        OriginVoice(
                            key=slide_key,
                            note=onote,
                            channel=och,
                            current_bend_st=obend,
                        )
                    )
                    for cnote, cch, calloc in self._converged_voices.pop(okey, ()):
                        cbend = self._voice_bend_st.pop(calloc, 0.0)
                        slide_ckey = self._next_slide_alloc_key(okey[1])
                        self._mpe.reassign(calloc, slide_ckey)
                        origin.append(
                            OriginVoice(
                                key=slide_ckey,
                                note=cnote,
                                channel=cch,
                                current_bend_st=cbend,
                            )
                        )
                    if seed_target:
                        self._last_aftertouch.pop(okey, None)
                        self._aftertouch_stroke.pop(okey, None)
                        eff_note = max(0, min(127, int(round(onote + obend))))
                        seeded_targets[okey] = TargetKey(
                            key=okey, note=eff_note, velocity=80, held=True
                        )

            _capture_source(self._sustained, seed_target=False)
            _capture_source(self._held_notes, seed_target=True)
            now_slide = time.monotonic()
            for w in self._glide_waiting:
                slide_key = self._next_slide_alloc_key(w.alloc_key[1])
                self._mpe.reassign(w.alloc_key, slide_key)
                self._voice_bend_st.pop(w.alloc_key, None)
                origin.append(
                    OriginVoice(
                        key=slide_key,
                        note=w.sounding_note,
                        channel=w.channel,
                        current_bend_st=w.bend_st,
                    )
                )
            self._glide_waiting.clear()
            for g in list(self._active_glides) + list(self._glide_he_converge):
                _, gb = g.bend_at(now_slide)
                if g in self._glide_he_converge:
                    gb = g.start_bend_st + self._glide_he_progress * (
                        g.end_bend_st - g.start_bend_st
                    )
                slide_key = self._next_slide_alloc_key(g.alloc_key[1])
                self._mpe.reassign(g.alloc_key, slide_key)
                self._voice_bend_st.pop(g.alloc_key, None)
                origin.append(
                    OriginVoice(
                        key=slide_key,
                        note=g.sounding_note,
                        channel=g.channel,
                        current_bend_st=gb,
                    )
                )
                if not g.is_converged:
                    eff_note = max(0, min(127, int(round(g.sounding_note + gb))))
                    seeded_targets[g.target_key] = TargetKey(
                        key=g.target_key, note=eff_note, velocity=80, held=True
                    )
            self._active_glides.clear()
            self._glide_he_converge.clear()
            self._glide_he_progress = 0.0
            self._slide_session = MpeChordSlideSession(
                origin=origin,
                targets=seeded_targets,
                timed_duration_s=self._chord_slide_ms / 1000.0,
            )
        if self._slide_session.started:
            return True
        key = (device, vk)
        self._slide_session.targets[key] = TargetKey(
            key=key, note=note, velocity=vel, held=True
        )
        return True

    def _try_chord_slide_target_note_off(self, vk: int, device: int) -> bool:
        sess = self._slide_session
        if sess is None:
            return False
        key = (device, vk)
        t_obj = sess.targets.get(key)
        if t_obj is None:
            return False
        t_obj.held = False
        if not sess.started:
            sess.targets.pop(key, None)
            if not sess.targets:
                for idx, o in enumerate(sess.origin):
                    orig_real = (0, o.key[1])
                    if idx == 0 or orig_real not in self._sustained:
                        self._mpe.reassign(o.key, orig_real)
                        self._sustained[orig_real] = o.note
                        if abs(o.current_bend_st) > 1e-6:
                            self._voice_bend_st[orig_real] = o.current_bend_st
                    else:
                        self._converged_voices.setdefault(orig_real, []).append(
                            (o.note, o.channel, o.key)
                        )
                        if abs(o.current_bend_st) > 1e-6:
                            self._voice_bend_st[o.key] = o.current_bend_st
                self._slide_session = None
            return True
        if not self._sustain_active_for_vk(vk, device):
            for v in sess.voices:
                if v.target_key == key and not v.released:
                    v.released = True
                    self.midi.note_off(v.sounding_note, channel=v.channel)
                    self.midi.pitch_bend(8192, v.channel)
                    self._voice_bend_st.pop(v.alloc_key, None)
                    if self._mpe.release(v.alloc_key) is not None:
                        self.midi.channel_aftertouch(0, v.channel)
        return True

    def set_key_remap(self, vk: int, raw: dict[str, Any] | None) -> None:
        if is_protected_vk(vk):
            return
        parsed = parse_key_remap(raw)
        with self._lock:
            self._release_remap_key_state(vk)
            if parsed is None:
                self._key_remaps.pop(vk, None)
            else:
                self._key_remaps[vk] = parsed
            self._rebuild_remap_bindings()
        if self._config_ref is not None:
            self._config_ref["key_remaps"] = key_remaps_to_config(self._key_remaps)
            self._persist_config()
        self._auto_refresh_kb_rgb()

    def clear_all_key_remaps(self) -> None:
        with self._lock:
            for vk in list(self._key_remaps):
                self._release_remap_key_state(vk)
            self._key_remaps.clear()
            self._rebuild_remap_bindings()
        if self._config_ref is not None:
            self._config_ref["key_remaps"] = {}
            self._persist_config()
        self._auto_refresh_kb_rgb()

    def apply_key_remaps(self, remaps: dict[int, KeyRemap]) -> None:
        with self._lock:
            for vk in list(self._key_remaps):
                self._release_remap_key_state(vk)
            self._key_remaps = {
                int(k): v for k, v in remaps.items() if not is_protected_vk(k)
            }
            self._rebuild_remap_bindings()
        if self._config_ref is not None:
            self._config_ref["key_remaps"] = key_remaps_to_config(self._key_remaps)
            self._persist_config()
        self._auto_refresh_kb_rgb()

    def reset_default_key_remaps(self) -> None:
        with self._lock:
            for vk in list(self._key_remaps):
                self._release_remap_key_state(vk)
            self._key_remaps = default_key_remaps()
            self._rebuild_remap_bindings()
        if self._config_ref is not None:
            self._config_ref["key_remaps"] = key_remaps_to_config(self._key_remaps)
            self._persist_config()
        self._auto_refresh_kb_rgb()

    def set_space_pedal_enabled(self, enabled: bool) -> None:
        en = bool(enabled)
        with self._lock:
            self._space_pedal_enabled = en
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
        if self.mpe:
            self.midi.channels = list(range(16))
            return
        chans = [int(self.midi.channel)]
        if self.dual_channel and self.channel_high_rows not in chans:
            chans.append(int(self.channel_high_rows))
        self.midi.channels = chans

    def set_mpe_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        with self._lock:
            mode_changed = self.mpe != val or (val and self.dual_channel)
            if mode_changed:
                self._silence()
                self.mpe = val
                if val:
                    self.dual_channel = False
                self._sync_midi_channel_list()
        if self._config_ref is not None:
            self._config_ref["mpe"] = bool(self.mpe)
            self._config_ref["dual_channel"] = bool(self.dual_channel)
            self._persist_config()

    def set_mpe_pb_range(self, semitones: float) -> None:
        val = max(1.0, min(96.0, float(semitones)))
        with self._lock:
            self._mpe_pb_range = val
        if self._config_ref is not None:
            self._config_ref["mpe_pb_range"] = val
            self._persist_config()

    def set_midi_channel(self, channel: int) -> None:
        ch = max(0, min(15, int(channel)))
        with self._lock:
            self.midi.channel = ch
            self._sync_midi_channel_list()
        if self._config_ref is not None:
            self._config_ref["channel"] = ch
            self._persist_config()

    def set_dual_channel(self, enabled: bool) -> None:
        val = bool(enabled)
        with self._lock:
            mode_changed = self.dual_channel != val or (val and self.mpe)
            if mode_changed:
                self._silence()
                self.dual_channel = val
                if val:
                    self.mpe = False
                self._sync_midi_channel_list()
        if self._config_ref is not None:
            self._config_ref["dual_channel"] = bool(self.dual_channel)
            self._config_ref["mpe"] = bool(self.mpe)
            self._persist_config()

    def set_channel_high_rows(self, channel: int) -> None:
        ch = max(0, min(15, int(channel)))
        with self._lock:
            self.channel_high_rows = ch
            self._sync_midi_channel_list()
        if self._config_ref is not None:
            self._config_ref["channel_high_rows"] = ch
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

    def overlay_geometry(self) -> tuple[int | None, int | None, int, int]:
        if self._config_ref is None:
            return None, None, 980, 520
        ov = self._config_ref.get("overlay") or {}
        x = ov.get("x")
        y = ov.get("y")
        w = max(720, int(ov.get("width", 980) or 980))
        h = max(380, int(ov.get("height", 520) or 520))
        return (
            int(x) if x is not None else None,
            int(y) if y is not None else None,
            w,
            h,
        )

    def set_overlay_geometry(self, x: int, y: int, width: int, height: int) -> None:
        if self._config_ref is None:
            return
        ov = self._config_ref.setdefault("overlay", {})
        ov["x"] = int(x)
        ov["y"] = int(y)
        ov["width"] = max(720, int(width))
        ov["height"] = max(380, int(height))
        self._persist_config()

    def settings_geometry(self) -> tuple[int | None, int | None, int, int]:
        if self._config_ref is None:
            return None, None, 920, 680
        ov = self._config_ref.get("overlay") or {}
        x = ov.get("settings_x")
        y = ov.get("settings_y")
        w = max(720, int(ov.get("settings_width", 920) or 920))
        h = max(480, int(ov.get("settings_height", 680) or 680))
        return (
            int(x) if x is not None else None,
            int(y) if y is not None else None,
            w,
            h,
        )

    def set_settings_geometry(self, x: int, y: int, width: int, height: int) -> None:
        if self._config_ref is None:
            return
        ov = self._config_ref.setdefault("overlay", {})
        ov["settings_x"] = int(x)
        ov["settings_y"] = int(y)
        ov["settings_width"] = max(720, int(width))
        ov["settings_height"] = max(480, int(height))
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

    def set_armed(self, armed: bool) -> None:
        want = bool(armed)
        if self.enabled != want:
            self._toggle()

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
        with self._lock:
            self._poll_hall_locked()

    def _poll_hall_locked(self) -> None:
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
                    ch = self._channel_for_key(key)
                    if self.mpe:
                        self.midi.channel_aftertouch(pressure, ch)
                    else:
                        self.midi.poly_aftertouch(note, pressure, ch)
                    self._last_aftertouch[key] = pressure
            if not self.mpe and self._channel_at_enabled:
                self._poll_channel_aftertouch(pressures)
        if not raw_note_edges:
            self._poll_hall_cc()
            self._sync_space_sustain_latch()
        self._poll_hall_pitch()
        self._poll_chord_slide_he()
        self._poll_legato_glide_he()
        self._poll_freeze_cc_he()
        self._poll_strum_he()
        if self._hall_log and self._hall_enabled:
            self._log_hall_samples()

    def _poll_hall_raw_notes(self, device: int = 0) -> None:
        for vk in self.offsets:
            remap = self._key_remaps.get(vk)
            if remap is not None and remap.action != "fixed_pitch":
                continue
            self._hall_raw_note_edge(vk, device)
        for vk, remap in self._key_remaps.items():
            if remap.action == "fixed_pitch" and vk not in self.offsets:
                self._hall_raw_note_edge(vk, device)

    def _effective_release_raw(self) -> int:
        act = self._hall_actuation_raw
        noise_floor = max(self._hall_release_raw, self._hall_rest_raw + 8)
        return min(max(1, act - 12), max(noise_floor, 28))

    def _is_note_key_active(self, key: tuple[int, int]) -> bool:
        """True if ``key`` is currently sounding or pending via held, fretted, slide, or glide."""
        if key in self._held_notes or key in self._fret_held_notes:
            return True
        if self._slide_session is not None and key in self._slide_session.targets and self._slide_session.targets[key].held:
            return True
        if any(
            g.target_key == key and not g.is_converged and not g.released_early
            for g in self._active_glides
        ):
            return True
        return any(p.key == key for p in self._glide_pending)

    def _active_he_watchdog_keys(self) -> list[tuple[int, int]]:
        """All note keys whose analog release must be watched."""
        keys = [
            k
            for k in self._held_notes
            if not self._is_latched_fixed_vk(k[1])
            and (
                k in self._chord_phys_held
                or not (k in self._strum_sounding_keys and self._strum_down_active)
            )
        ]
        keys.extend(k for k in self._fret_held_notes if k not in self._held_notes)
        if self._slide_session is not None:
            keys.extend(k for k, t in self._slide_session.targets.items() if t.held)
        keys.extend(
            g.target_key
            for g in self._active_glides
            if not g.is_converged and not g.released_early
        )
        keys.extend(p.key for p in self._glide_pending)
        return keys

    def _poll_hall_note_watchdog(self, device: int = 0) -> None:
        """Turn off sounding notes when analog has been at or below release long enough."""
        if not self._hall_analog:
            return
        now = time.monotonic()
        confirm = self._hall_release_confirm_s
        rel = self._effective_release_raw()
        for key in self._active_he_watchdog_keys():
            dev, vk = key
            _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
            if slot < 0:
                continue
            if raw <= rel:
                since = self._hall_release_below_since.get(key)
                if since is None:
                    self._hall_release_below_since[key] = now
                    since = now
                if confirm <= 0.0 or (now - since) >= confirm:
                    self._hall_release_below_since.pop(key, None)
                    self._release_note_key(vk, dev, raw=raw)
                    self._hall_rearmed.add(key)
            else:
                self._hall_release_below_since.pop(key, None)

    def _reattack_sustained(self, vk: int, device: int, note: int | None = None) -> bool:
        key = (device, vk)
        if key not in self._sustained:
            return False
        reattack_note = self._sustained[key] if note is None else note
        if (
            self._hall_enabled
            and self._hall_reader_ready()
            and self._hall_analog is not None
            and self._hall_key_has_sensor(vk)
        ):
            features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
            vel = self._strike_midi_velocity(features)
            self._hall_analog.set_key_pressed(vk, True)
        else:
            vel = self._velocity_model.sample(hold_delta=self._sample_hold_delta_for_vk(vk))
        if not self._is_fixed_pitch_vk(vk):
            if self._is_strum_silent_fret_active():
                old_note = self._sustained.pop(key)
                self._note_off_key(key, old_note)
                self._chord_phys_held[key] = reattack_note
                self._fret_held_notes[key] = reattack_note
                return True
            if self._try_chord_slide_target_note_on(vk, device, reattack_note, vel):
                return True
            if self._try_legato_glide_note_on(vk, device, reattack_note, vel):
                return True
        old_note = self._sustained.pop(key)
        self._note_off_key(key, old_note)
        self._emit_new_note_on(vk, device, reattack_note, vel, discard_rearm=True)
        return True

    def _channel_for_key(self, key: tuple[int, int]) -> int:
        remap = self._key_remaps.get(key[1])
        if remap is not None and remap.action == "fixed_pitch" and remap.channel is not None:
            return int(remap.channel)
        if self.mpe:
            ch = self._mpe.channel_for(key)
            if ch is not None:
                return ch
        return self._channel_for_vk(key[1], key[0])

    def _note_off_key(
        self, key: tuple[int, int], note: int, *, ignore_runtime_error: bool = False
    ) -> int:
        ch = self._channel_for_key(key)
        self._voice_bend_st.pop(key, None)
        mpe_owned = self.mpe and self._mpe.channel_for(key) is not None
        try:
            self.midi.note_off(note, channel=ch)
            if mpe_owned:
                self.midi.pitch_bend(8192, ch)
                if self._mpe.release(key) is not None:
                    self.midi.channel_aftertouch(0, ch)
        except RuntimeError:
            if mpe_owned:
                self._mpe.release(key)
            if not ignore_runtime_error:
                raise
        return ch

    def _emit_new_note_on(
        self,
        vk: int,
        device: int,
        note: int,
        vel: int,
        *,
        discard_rearm: bool = False,
        allow_glide_slide: bool = True,
    ) -> None:
        key = (device, vk)
        remap = self._key_remaps.get(vk)
        is_fixed_pitch = remap is not None and remap.action == "fixed_pitch"
        explicit_ch = (
            int(remap.channel)
            if is_fixed_pitch and remap.channel is not None
            else None
        )
        if not is_fixed_pitch and allow_glide_slide:
            if self._try_chord_slide_target_note_on(vk, device, note, vel):
                if discard_rearm:
                    self._hall_rearmed.discard(key)
                return
            if self._try_legato_glide_note_on(vk, device, note, vel):
                if discard_rearm:
                    self._hall_rearmed.discard(key)
                return
        if self.mpe and explicit_ch is None:
            ch, evicted = self._mpe.allocate(key)
            if evicted is not None:
                old_note = self._held_notes.pop(evicted, None)
                if old_note is not None:
                    self._last_aftertouch.pop(evicted, None)
                    self._aftertouch_stroke.pop(evicted, None)
                    self._aftertouch_note_released(evicted[1], evicted[0])
                    self.midi.note_off(old_note, channel=ch)
                old_sustained = self._sustained.pop(evicted, None)
                if old_sustained is not None:
                    self.midi.note_off(old_sustained, channel=ch)
            self.midi.channel_aftertouch(0, ch)
            if abs(self._whammy_bend_st) > 1e-6:
                self.midi.pitch_bend(
                    semitones_to_pb(self._whammy_bend_st, self._mpe_pb_range), ch
                )
        else:
            ch = (
                explicit_ch
                if explicit_ch is not None
                else self._channel_for_vk(vk, device)
            )
        self.midi.note_on(note, vel, ch)
        self._held_notes[key] = note
        if is_fixed_pitch and remap is not None and remap.latch:
            self._latched_fixed_vks.add(vk)
        self._arm_aftertouch_stroke(vk, key)
        self._aftertouch_register_note_on(vk, device)
        if discard_rearm:
            self._hall_rearmed.discard(key)
        if self.debug:
            self.on_status(
                f"  note-on {note} ch={ch} vel={vel} held={list(self._held_notes.values())}"
            )

    def _toggle_off_latched_fixed_note(
        self, vk: int, device: int, *, raw: int | None = None
    ) -> None:
        key = (device, vk)
        self._latched_fixed_vks.discard(vk)
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        note = self._held_notes.pop(key, None)
        self._last_aftertouch.pop(key, None)
        self._aftertouch_stroke.pop(key, None)
        if note is not None:
            self._aftertouch_note_released(vk, device)
            ch = self._note_off_key(key, note)
            self._release_converged_voices(key)
            if self.debug:
                extra = f" raw={raw}" if raw is not None else ""
                self.on_status(f"  latch-off {note} ch={ch}{extra}")

    def _hall_raw_note_edge(self, vk: int, device: int) -> None:
        key = (device, vk)
        travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        if slot < 0:
            return
        if raw <= self._effective_release_raw():
            self._hall_rearmed.add(key)
        if key in self._held_notes:
            if (
                not self._is_fixed_pitch_vk(vk)
                and key not in self._chord_phys_held
                and key in self._strum_sounding_keys
                and self._is_strum_silent_fret_active()
            ):
                note = self._note_for_vk(vk, device)
                if note is not None:
                    self._hall_analog.set_key_pressed(vk, True)
                    self._chord_phys_held[key] = note
                    self._fret_held_notes[key] = note
                    self._hall_rearmed.discard(key)
                return True
            if (
                self._is_latched_fixed_vk(vk)
                and key in self._hall_rearmed
                and raw >= self._hall_actuation_raw
            ):
                self._hall_rearmed.discard(key)
                self._toggle_off_latched_fixed_note(vk, device, raw=raw)
            return True
        if self._is_note_key_active(key):
            return
        if key not in self._hall_rearmed:
            return
        if raw >= self._hall_actuation_raw:
            note = self._note_for_vk(vk, device)
            if note is None:
                return
            if self._reattack_sustained(vk, device, note):
                return
            if not self._is_fixed_pitch_vk(vk):
                self._chord_phys_held[key] = note
                if self._is_strum_silent_fret_active():
                    self._hall_analog.set_key_pressed(vk, True)
                    self._fret_held_notes[key] = note
                    self._hall_rearmed.discard(key)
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
            self._emit_new_note_on(vk, device, note, vel, discard_rearm=True)

    def _release_note_key(self, vk: int, device: int, *, raw: int | None = None) -> None:
        key = (device, vk)
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        self._chord_phys_held.pop(key, None)
        self._fret_held_notes.pop(key, None)
        if self._try_chord_slide_target_note_off(vk, device):
            return
        if self._try_legato_glide_note_off(vk, device):
            return
        self._strum_sounding_keys.discard(key)
        note = self._held_notes.pop(key, None)
        self._last_aftertouch.pop(key, None)
        self._aftertouch_stroke.pop(key, None)
        if note is not None:
            self._aftertouch_note_released(vk, device)
        if note is None:
            return
        if self._hold_released_note(vk, device):
            self._sustained[key] = note
            if self.debug:
                extra = f" raw={raw}" if raw is not None else ""
                self.on_status(f"  sustain-hold {note} ch={self._channel_for_key(key)}{extra}")
        else:
            ch = self._note_off_key(key, note)
            self._release_converged_voices(key)
            if self.debug:
                extra = f" raw={raw}" if raw is not None else ""
                self.on_status(f"  note-off {note} ch={ch}{extra}")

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

    def _rctrl_zone_semitones(self) -> int:
        if not self.enabled:
            return 0
        return 12 if self._rctrl else 0

    def _left_arrow_semitones(self) -> int:
        if not self.enabled:
            return 0
        return 24 if self._left_arrow else 0

    def _remap_octave_semitones(self, *, top: bool) -> int:
        if not self.enabled:
            return 0
        total = 0
        want = "top" if top else "bottom"
        for vk in self._remapped_down_vks:
            remap = self._key_remaps.get(vk)
            if remap is None or remap.action != "octave_shift":
                continue
            if remap.target_rows in ("both", want):
                total += int(remap.semitones)
        return total

    def _hold_octave_upper(self) -> int:
        return (
            self._high_row_octave_offset
            + self._f_upper_semitones()
            + self._remap_octave_semitones(top=True)
        )

    def _hold_octave_lower(self) -> int:
        shift = self._lower_row_octave_offset + self._remap_octave_semitones(top=False)
        shift += self._rctrl_zone_semitones()
        shift += self._left_arrow_semitones()
        return shift

    def _hold_octave_status(self) -> str:
        upper = self._hold_octave_upper()
        lower = self._hold_octave_lower()
        if not upper and not lower:
            return ""
        parts: list[str] = []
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
        self._installed = True
        self._emit_status()

    def close(self) -> None:
        """Unhook, panic MIDI, and restore OS key/Caps state. Safe to call twice."""
        self.uninstall()

    def uninstall(self) -> None:
        # Unhook before taking _lock: the hook proc waits on that lock.
        self.enabled = False
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
        self._installed = False
        with self._lock:
            extra_vks = self._extra_vks_no_caps(
                [vk for _dev, vk in self._held_notes]
                + [vk for _dev, vk in self._sustained]
            )
            self._silence()
            self._restore_os_keyboard(extra_vks=extra_vks)
            self._clear_modifier_tracking()

    def _emit_status(self) -> None:
        state = "ON" if self.enabled else "OFF"
        self.on_status(
            f"[{state}] layout={self.layout} {self._velocity_status()}"
            f" pitch={self._last_pitch}"
            f" transpose={self._transpose}"
            f"{self._octave_status()}{self._hold_octave_status()}"
            f" pedalL={'on' if self._pedal_low else 'off'}"
            f" pedalH={'on' if self._pedal_high else 'off'}"
        )

    def _silence(self) -> None:
        space_active = self._space_midi_sustain_active()
        space_channels = set(self._space_sustain_channels()) if space_active else set()
        low_ch = int(self.midi.channel)
        high_ch = int(self.channel_high_rows)
        had_low = (
            self._pedal_low
            or low_ch in space_channels
            or self._analog_sustain_on_channel(low_ch)
        )
        had_high = (
            self._pedal_high
            or high_ch in space_channels
            or (self.dual_channel and self._analog_sustain_on_channel(high_ch))
        )
        self._space = False
        self._space_devices.clear()
        self._space_cc_sustain_engaged = False
        self._space_sustain_engaged = False
        self._pedal_low = False
        self._pedal_high = False
        self._remapped_down_vks.clear()
        self._remap_sustain_low = False
        self._remap_sustain_high = False
        try:
            if self.mpe:
                if space_active:
                    self.midi.sustain(False, 0)
            elif self.dual_channel:
                if had_low:
                    self.midi.sustain(False, self.midi.channel)
                if had_high and high_ch != low_ch:
                    self.midi.sustain(False, self.channel_high_rows)
            elif space_active:
                self.midi.sustain(False, self._space_sustain_channel())
        except RuntimeError:
            pass
        self._abort_chord_slide_silence()
        self._abort_legato_glide_silence()
        for key, note in list(self._sustained.items()):
            self._note_off_key(key, note, ignore_runtime_error=True)
            self._release_converged_voices(key, ignore_runtime_error=True)
        for key in list(self._converged_voices):
            self._release_converged_voices(key, ignore_runtime_error=True)
        self._sustained.clear()
        self._held_notes.clear()
        self._chord_phys_held.clear()
        self._fret_held_notes.clear()
        self._strum_sounding_keys.clear()
        self._strum_session = None
        self._strum_down_active.clear()
        self._strum_auto_fret_until = 0.0
        self._strum_rearmed.clear()
        self._strum_fret_held.clear()
        self._strum_fret_rearmed.clear()
        self._latched_fixed_vks.clear()
        self._latched_fixed_phys_down.clear()
        self._mpe.clear()
        self._voice_bend_st.clear()
        self._whammy_bend_st = 0.0
        self._chord_slide_down = False
        self._chord_slide_he_latched_vk = None
        self._legato_glide_down = False
        self._freeze_cc_down = False
        self._last_aftertouch.clear()
        self._aftertouch_stroke.clear()
        self._aftertouch_key_order.clear()
        self._last_channel_aftertouch.clear()
        self._hall_rearmed.clear()
        self._hall_release_below_since.clear()
        self._lwin_down = False
        self._rwin_down = False
        self._left_arrow = False
        self._pitch = float(PITCH_CENTER)
        self._last_pitch = PITCH_CENTER
        for binding in self._hall_cc_bindings:
            if binding.mode == "toggle":
                binding.down = False
                binding.stroke_peak = 0
                binding.press_ceiling = 0
                binding.toggle_rearmed = True
                continue
            if binding.down or binding.last_value > 0 or binding.frozen_value is not None:
                binding.down = False
                binding.stroke_peak = 0
                binding.press_ceiling = 0
                binding.frozen_value = None
                binding.freeze_until = 0.0
                binding.freeze_armed_pickup = False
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
        os_key_event(user32, vk, up=up)

    def _flush_modifiers_to_os(self) -> None:
        """Release OS modifier state after swallowing the arm chord or notes.

        Injected key-ups are ignored by the hook (LLKHF_INJECTED), so
        `_tgl_*` still follows the physical keys for the next arm chord.
        """
        for vk in FLUSH_MODIFIER_VKS:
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
        self._swallow_overlay_vk_up = False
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
        vks.extend(RESTORE_EXTRA_VKS)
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
            self._silence()
            self._restore_os_keyboard(extra_vks=extra_vks)
        self._emit_status()

    @staticmethod
    def _is_modifier_side(
        vk: int, flags: int, codes: tuple[int, int, int], want_vk: int
    ) -> bool:
        return vk in codes and canonical_modifier_vk(vk, flags) == want_vk

    def _is_left_alt(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(vk, flags, (VK_MENU, VK_LMENU, VK_RMENU), VK_LMENU)

    def _is_right_alt(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(vk, flags, (VK_MENU, VK_LMENU, VK_RMENU), VK_RMENU)

    def _any_alt(self) -> bool:
        return self._lalt or self._ralt

    def _octave_status(self) -> str:
        octs = self._octave.get(0, 0)
        if not octs:
            return ""
        return f" oct={octs // 12:+d}"

    def _is_fixed_pitch_vk(self, vk: int) -> bool:
        remap = self._key_remaps.get(vk)
        return remap is not None and remap.action == "fixed_pitch"

    def _is_latched_fixed_vk(self, vk: int) -> bool:
        remap = self._key_remaps.get(vk)
        return remap is not None and remap.action == "fixed_pitch" and bool(remap.latch)

    def _hall_key_has_sensor(self, vk: int) -> bool:
        return (
            self._hall_analog is not None
            and self._hall_analog.read_travel_detail(vk)[2] >= 0
        )

    def _note_for_vk(self, vk: int, device: int = 0) -> int | None:
        remap = self._key_remaps.get(vk)
        if remap is not None:
            if remap.action == "fixed_pitch":
                return int(remap.note)
            return None
        return self._natural_note(vk, device)

    def _natural_note(self, vk: int, device: int = 0) -> int | None:
        return resolve_mapped_midi_note(
            vk,
            layout=self.layout,
            root_note=self.root_note,
            offsets=self.offsets,
            transpose=self._transpose,
            octave=self._octave.get(device, 0),
            upper_hold=self._hold_octave_upper(),
            lower_hold=self._hold_octave_lower(),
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
        if (not self._lalt and not self._ralt) or user32 is None:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_LCONTROL) & 0x8000
            or user32.GetAsyncKeyState(VK_RCONTROL) & 0x8000
        )

    def _shift_physically_down(self) -> bool:
        if (not self._lalt and not self._ralt) or user32 is None:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_LSHIFT) & 0x8000
            or user32.GetAsyncKeyState(VK_RSHIFT) & 0x8000
        )

    def _vk_physically_down(self, vk: int) -> bool:
        if (not self._lalt and not self._ralt) or user32 is None:
            return False
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def _hook_tracks_key_down(self, vk: int) -> bool:
        """LL hook key-down state; reliable when GetAsyncKeyState lies under swallow."""
        return vk in self._overlay_down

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
            if self.enabled:
                if vk in self._key_remaps:
                    return self._handle_remapped_key(vk, True, device)
                if vk in self.offsets:
                    return self._handle_mapped_note(vk, True, device)
            return False
        if self._toggle_chord_modifiers_down():
            self._toggle()
            self._swallow_arm_vk_up = True
            return True
        if self.enabled:
            if vk in self._key_remaps:
                return self._handle_remapped_key(vk, False, device)
            if vk in self.offsets:
                return self._handle_mapped_note(vk, False, device)
        return False

    def _handle_overlay_chord_key(
        self, vk: int, _flags: int, is_up: bool, _device: int
    ) -> bool | None:
        """Show/hide overlay map on Ctrl+Shift+M. None if not handled."""
        if vk != 0x4D:  # VK_M
            return None
        if is_up:
            if self._swallow_overlay_vk_up:
                self._swallow_overlay_vk_up = False
                return True
            return None
        if self._toggle_chord_modifiers_down():
            if not self._swallow_overlay_vk_up:
                self.overlay_visible = not self.overlay_visible
            self._swallow_overlay_vk_up = True
            return True
        return None

    def _is_left_ctrl(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(
            vk, flags, (VK_CONTROL, VK_LCONTROL, VK_RCONTROL), VK_LCONTROL
        )

    def _is_right_ctrl(self, vk: int, flags: int) -> bool:
        return self._is_modifier_side(
            vk, flags, (VK_CONTROL, VK_LCONTROL, VK_RCONTROL), VK_RCONTROL
        )

    def _device_channels(self, _device: int) -> tuple[int, int]:
        return (self.midi.channel, self.channel_high_rows)

    def _low_channel_vks(self) -> frozenset[int]:
        """Top-hand note keys: low-rows / channel 1 side of Dual channel."""
        return self._upper_octave_shift_vks

    def _high_channel_vks(self) -> frozenset[int]:
        """Bottom-hand note keys: high-rows / channel 2 side of Dual channel."""
        return self._lower_octave_shift_vks

    def _channel_for_vk(self, vk: int, device: int = 0) -> int:
        remap = self._key_remaps.get(vk)
        if remap is not None and remap.action == "fixed_pitch" and remap.channel is not None:
            return int(remap.channel)
        chord, high = self._device_channels(device)
        if self.dual_channel and vk in self._high_channel_vks():
            return high
        return chord

    def _channels_for_sustain_rows(self, rows: str) -> list[int]:
        if self.mpe:
            return [0]
        low = int(self.midi.channel)
        if not self.dual_channel:
            return [low]
        high = int(self.channel_high_rows)
        if rows == "high":
            return [high]
        if rows == "low":
            return [low]
        if low == high:
            return [low]
        return [low, high]

    def _channels_for_cc_binding(self, binding: _HallCcBinding) -> list[int]:
        if binding.channel is not None:
            return [int(binding.channel)]
        remap = self._key_remaps.get(binding.vk)
        if remap is not None and remap.action == "sustain" and int(binding.cc_num) == 64:
            return self._channels_for_sustain_rows(remap.target_rows)
        if (
            binding.cc_num == 64
            and binding.vk == VK_SPACE
            and binding is self._space_default_cc_binding
        ):
            return self._channels_for_sustain_rows("both")
        return [self._lead_channel()]

    def _send_cc_binding(self, binding: _HallCcBinding, value: int) -> None:
        for ch in self._channels_for_cc_binding(binding):
            self.midi.control_change(binding.cc_num, value, ch)

    def _lead_channel(self) -> int:
        if self.mpe:
            return 0
        if self.dual_channel:
            return self.channel_high_rows
        return self.midi.channel

    def _space_sustain_channel(self) -> int | None:
        if self.mpe:
            return 0
        if self.dual_channel:
            return self.midi.channel
        return None

    def _update_space_cc_sustain_state(self, mapped_cc: int) -> None:
        if mapped_cc <= self._space_sustain_off_cc:
            self._space_cc_sustain_engaged = False
        elif mapped_cc >= self._space_sustain_on_cc:
            self._space_cc_sustain_engaged = True

    def _space_is_sustain_control(self) -> bool:
        remap = self._key_remaps.get(VK_SPACE)
        return remap is None or remap.action == "sustain"

    def _hall_cc_sustain_engaged(self, binding: _HallCcBinding | None) -> bool:
        if binding is None or int(binding.cc_num) != 64:
            return False
        if binding.down and binding.last_value < 0:
            return True
        if binding.last_value < 0:
            return False
        return binding.last_value > self._space_sustain_off_cc

    def _hall_space_pedal_engaged(self) -> bool:
        if not self._hall_reader_ready() or not self._space_is_sustain_control():
            return False
        binding = self._hall_cc_for_vk(VK_SPACE)
        if self._hall_cc_sustain_engaged(binding):
            return True
        return self._space_cc_sustain_engaged

    def _analog_sustain_on_channel(self, ch: int) -> bool:
        if not self._hall_reader_ready():
            return False
        for vk, remap in self._key_remaps.items():
            if remap.action != "sustain" or remap.sustain_mode != "analog":
                continue
            binding = self._remap_cc_by_vk.get(vk)
            if not self._hall_cc_sustain_engaged(binding):
                continue
            if ch in self._channels_for_sustain_rows(remap.target_rows):
                return True
        return False

    def _space_midi_sustain_active(self) -> bool:
        if not self._space_is_sustain_control():
            return False
        key_down = (
            self._space
            or bool(self._space_devices)
            or self._hall_space_pedal_engaged()
        )
        if self._space_invert:
            return not key_down
        return key_down

    def _space_sustain_channels(self) -> list[int]:
        remap = self._key_remaps.get(VK_SPACE)
        if remap is not None and remap.action == "sustain":
            return self._channels_for_sustain_rows(remap.target_rows)
        binding = self._space_default_cc_binding
        if binding is not None and binding.channel is not None:
            return [int(binding.channel)]
        return self._channels_for_sustain_rows("both")

    def _space_on_channel(self, ch: int) -> bool:
        if not self._space_midi_sustain_active():
            return False
        return ch in self._space_sustain_channels()

    def _emit_chord_sustain(self) -> None:
        self.midi.sustain(
            self._space_on_channel(self.midi.channel) or self._pedal_low,
            self.midi.channel,
        )

    def _emit_space_sustain(self) -> None:
        self._emit_chord_sustain()
        if self.dual_channel:
            self._emit_lead_sustain()

    def _emit_lead_sustain(self) -> None:
        down = self._pedal_high or self._space_on_channel(self.channel_high_rows)
        self.midi.sustain(down, self.channel_high_rows)

    def _pedal_for_vk(self, vk: int) -> bool:
        if self.mpe and (self._chord_slide_down or self._space_midi_sustain_active()):
            return True
        if vk in self._low_channel_vks():
            return self._pedal_low
        if vk in self._high_channel_vks():
            return self._pedal_high
        return self._pedal_low and self._pedal_high

    def _sustain_active_for_vk(self, vk: int, device: int = 0) -> bool:
        """Whether sustain CC (or split pedal) would keep this key's channel ringing."""
        if self._chord_slide_down and self.mpe:
            return True
        low_vks = self._low_channel_vks()
        high_vks = self._high_channel_vks()
        if self.mpe or not self.dual_channel:
            if vk in low_vks and self._pedal_low:
                return True
            if vk in high_vks and self._pedal_high:
                return True
            if vk not in low_vks and vk not in high_vks and self._pedal_low and self._pedal_high:
                return True
            return self._space_on_channel(self._space_sustain_channel())
        if vk in low_vks:
            return self._dual_row_sustain_active(self.midi.channel, self._pedal_low)
        if vk in high_vks:
            return self._dual_row_sustain_active(
                self.channel_high_rows, self._pedal_high
            )
        ch = self._channel_for_vk(vk, device)
        return self._space_on_channel(ch) or self._analog_sustain_on_channel(ch)

    def _dual_row_sustain_active(self, ch: int, pedal: bool) -> bool:
        return (
            pedal
            or self._space_on_channel(ch)
            or self._analog_sustain_on_channel(ch)
        )

    def _hold_released_note(self, vk: int, device: int = 0) -> bool:
        """Keep a released note sounding until this key's sustain ends."""
        if self.dual_channel and not self.mpe:
            return self._sustain_active_for_vk(vk, device)
        return self._pedal_for_vk(vk)

    def _flush_sustained_without_active_pedal(self, *, low: bool | None = None) -> None:
        """Note-off sustained keys once no pedal still holds them (incl. HE Space CC 0)."""
        for key in list(self._sustained):
            vk, dev = key[1], key[0]
            if low is not None:
                band = self._low_channel_vks() if low else self._high_channel_vks()
                if vk not in band:
                    continue
            if key in self._held_notes:
                self._sustained.pop(key, None)
                continue
            if self._sustain_active_for_vk(vk, dev):
                continue
            note = self._sustained.pop(key)
            self._note_off_key(key, note)
            self._release_converged_voices(key)

    def _sync_space_sustain_latch(self) -> None:
        """On sustain disengage, flush ghost _sustained."""
        engaged = self._space_midi_sustain_active()
        if self._space_sustain_engaged and not engaged:
            self._flush_sustained_without_active_pedal()
        self._space_sustain_engaged = engaged

    def _on_sustain_cc_changed(self) -> None:
        """Release held notes once the sustain CC for their row has ended."""
        self._sync_space_sustain_latch()
        self._flush_sustained_without_active_pedal()

    def _set_pedal(self, low: bool, down: bool) -> None:
        if low:
            if self._pedal_low == down:
                return
            self._pedal_low = down
            if self.dual_channel and not self.mpe:
                self._emit_chord_sustain()
                if not down:
                    self._flush_sustained_without_active_pedal(low=True)
            elif not down:
                self._flush_sustained_without_active_pedal()
        else:
            if self._pedal_high == down:
                return
            self._pedal_high = down
            if self.dual_channel and not self.mpe:
                self._emit_lead_sustain()
                if not down:
                    self._flush_sustained_without_active_pedal(low=False)
            elif not down:
                self._flush_sustained_without_active_pedal()
        if self.debug:
            which = "low-rows" if low else "high-rows"
            self.on_status(f"  split-sustain {which}={'on' if down else 'off'}")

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
            self._ingest_key(vk, flags, is_up, 0)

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
        if self._is_latched_fixed_vk(vk):
            return
        if self._hall_analog is not None:
            self._hall_analog.set_key_pressed(vk, False)
        key = (device, vk)
        if not self._is_note_key_active(key):
            return
        raw = 0
        slot = -1
        if self._hall_analog is not None:
            _travel, raw, slot = self._hall_analog.read_travel_detail(vk)
        rel = self._effective_release_raw()
        if slot >= 0 and raw >= self._hall_actuation_raw:
            return
        self._release_note_key(vk, device, raw=raw)
        if slot < 0 or raw <= rel:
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

    def _auto_refresh_kb_rgb(self) -> None:
        if not self._manual_kb_rgb and self.scale_light_enabled:
            self.request_scale_light_refresh(force=False)

    def set_manual_kb_rgb(self, enabled: bool) -> None:
        with self._lock:
            self._manual_kb_rgb = bool(enabled)
        self._persist_scale_light()

    def upload_keyboard_rgb(self) -> None:
        self.request_scale_light_refresh(force=True)

    def set_scale_light_message(self, message: str) -> None:
        with self._lock:
            self._scale_light_message = str(message)

    def set_scale_light_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.scale_light_enabled = bool(enabled)
        self._persist_scale_light()
        if self.scale_light_enabled:
            self._auto_refresh_kb_rgb()

    def set_scale_mode(self, mode: str) -> None:
        changed = False
        with self._lock:
            mode = str(mode).strip().lower()
            if self._scale_mode != mode:
                self._scale_mode = mode
                changed = True
        if changed:
            self._persist_scale_light()
            self._auto_refresh_kb_rgb()

    def set_scale_tonic_pc(self, pc: int) -> None:
        changed = False
        with self._lock:
            pc = int(pc) % 12
            if self._scale_tonic_pc != pc:
                self._scale_tonic_pc = pc
                changed = True
        if changed:
            self._emit_status()
        # Persist even when the selected tonic matches the runtime value. This
        # also repairs stale/missing config state after a reset or config reload.
        self._persist_scale_light()
        if changed:
            self._auto_refresh_kb_rgb()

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
        self._auto_refresh_kb_rgb()

    def set_lower_row_octave_offset(self, semitones: int) -> None:
        with self._lock:
            self._lower_row_octave_offset = int(semitones)
        self._emit_status()
        self._persist_overlay_layout()
        self._auto_refresh_kb_rgb()

    def _clamp_transpose(self, semitones: int) -> int:
        return max(-24, min(24, int(semitones)))

    def set_transpose(self, semitones: int) -> None:
        changed = False
        with self._lock:
            old_tr = self._transpose
            target = self._clamp_transpose(semitones)
            if old_tr != target:
                delta = target - old_tr
                self._transpose = target
                self._scale_tonic_pc = (self._scale_tonic_pc + delta) % 12
                changed = True
        if changed:
            self._emit_status()
            self._persist_scale_light()
            self._auto_refresh_kb_rgb()

    def nudge_transpose(self, delta: int) -> None:
        with self._lock:
            old_tr = self._transpose
            target = self._clamp_transpose(old_tr + int(delta))
            if target == old_tr:
                return
            actual_delta = target - old_tr
            self._transpose = target
            self._scale_tonic_pc = (self._scale_tonic_pc + actual_delta) % 12
        self._emit_status()
        self._persist_scale_light()
        self._auto_refresh_kb_rgb()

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
                "key_remaps": dict(self._key_remaps),
            }

    def _vk_physical_down(self, vk: int) -> bool:
        if (not self._lalt and not self._ralt) or user32 is None:
            return False
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def _overlay_highlight_down_vks(
        self, *, space_physical: bool | None = None
    ) -> set[int]:
        """Highlight set for the map UI: hook state only, never MIDI side effects."""
        hall_ready = self._hall_reader_ready()
        down = set(self._overlay_down)
        if self.offsets:
            down.difference_update(self.offsets)
        down.difference_update(_OVERLAY_HALL_VKS)
        down.difference_update(self._remap_cc_by_vk)
        down.difference_update(self._remap_pitch_by_vk)
        for rvk, remap in self._key_remaps.items():
            if remap.action == "fixed_pitch":
                down.discard(rvk)
        if not hall_ready:
            if self._space:
                down.add(VK_SPACE)
            down.update(self._remapped_down_vks)
        for _device, vk in self._held_notes:
            down.add(vk)
        for _device, vk in self._chord_phys_held:
            down.add(vk)
        for _device, vk in self._fret_held_notes:
            down.add(vk)
        down.update(self._strum_down_active)
        for fvk in self._strum_fret_vks:
            f_remap = self._key_remaps.get(fvk)
            if f_remap is not None and f_remap.latch:
                if self._strum_fret_toggled:
                    down.add(fvk)
            elif fvk in self._strum_fret_held:
                down.add(fvk)
        for binding in self._hall_cc_bindings:
            if binding.mode == "toggle":
                if binding.toggle_on:
                    down.add(binding.vk)
                continue
            if not binding.down:
                continue
            if (
                binding.vk == VK_SPACE
                and binding.last_value <= 0
                and not (
                    self._vk_physical_down(VK_SPACE)
                    if space_physical is None
                    else space_physical
                )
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
        space_physical = self._vk_physical_down(VK_SPACE)
        with self._lock:
            down = self._overlay_highlight_down_vks(space_physical=space_physical)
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
                down_vks=frozenset(down),
                velocity_presets=tuple(int(p) for p in self._velocity_model.presets),
                hall_velocity=self._hall_enabled,
                hall_hardware_ready=bool(
                    self._hall_analog is not None and self._hall_analog.ready
                ),
                settings_vel_mode=str(self._velocity_model.mode),
                settings_vel_baseline=int(self._velocity_model.level),
                settings_vel_sd=float(self._velocity_model.humanize.sd),
                settings_vel_correlation=float(self._velocity_model.humanize.correlation),
                space_cc=None if space is None else int(space.cc_num),
                rctrl_bend=self._hall_pitch_for_vk(VK_RCONTROL) is not None,
                lctrl_bend=self._hall_pitch_for_vk(VK_LCONTROL) is not None,
                win_bend=self._hall_pitch_for_vk(VK_LWIN) is not None,
                scale_light_enabled=self.scale_light_enabled,
                keyboard_rgb_supported=self.keyboard_rgb_supported(),
                scale_mode=self._scale_mode,
                scale_tonic_pc=self._scale_tonic_pc,
                lock_tonic_position=self._lock_tonic_position,
                scale_light_message=self._scale_light_message,
                scale_fun_keys=bool(self._scale_fun_keys),
                strike_cal_enabled=self._strike_calibration.enabled,
                strike_cal_midi_soft=int(self._strike_calibration.midi_soft),
                strike_cal_midi_hard=int(self._strike_calibration.midi_hard),
                strike_cal_signal_soft=float(self._strike_calibration.signal_soft),
                strike_cal_signal_hard=float(self._strike_calibration.signal_hard),
                strike_cal_hint=str(self._strike_calibration.ready_hint),
                strike_cal_sweep_active=self._cal.sweep_active,
                strike_cal_sweep_samples=self.strike_calibration_sweep_samples(),
                strike_cal_sweep_min_samples=MIN_SWEEP_SAMPLES,
                strike_cal_knots=tuple(
                    (float(k.signal), int(k.midi))
                    for k in self._strike_calibration.knots
                ),
                strike_cal_cluster_active=self._cal.cluster_active,
                strike_cal_cluster_samples=self._cal.cluster_samples_count(),
                strike_cal_cluster_count=len(self._cal.cluster_summaries()),
                strike_cal_clusters=self._cal.cluster_summaries(),
                settings_midi_port=str(self._midi_port_name),
                settings_midi_channel=int(self.midi.channel),
                settings_dual_channel=bool(self.dual_channel),
                settings_mpe=bool(self.mpe),
                settings_mpe_pb_range=float(self._mpe_pb_range),
                settings_channel_high_rows=int(self.channel_high_rows),
                settings_actuation_raw=int(self._hall_actuation_raw),
                settings_hall_scale_max=(
                    int(self._hall_analog.travel_scale_max())
                    if self._hall_analog is not None
                    else 800
                ),
                settings_stroke_max_ms=int(round(self.settings_stroke_max_ms())),
                settings_aftertouch_enabled=bool(self._aftertouch_enabled),
                settings_channel_at=bool(self._channel_at_enabled),
                settings_aftertouch_deadzone=float(self._aftertouch_curve.deadzone),
                settings_aftertouch_start_pct=int(self._aftertouch_start_pct),
                settings_aftertouch_end_pct=int(self._aftertouch_end_pct),
                settings_chord_slide_ms=int(self._chord_slide_ms),
                settings_chord_slide_smooth_ms=int(self._chord_slide_smooth_ms),
                settings_legato_glide_grace_ms=int(self._legato_glide_grace_ms),
                settings_legato_glide_finish_on_release=bool(
                    self._legato_glide_finish_on_release
                ),
                settings_freeze_cc_grace_ms=int(self._freeze_cc_grace_ms),
                settings_freeze_cc_pickup_tolerance=int(self._freeze_cc_pickup_tolerance),
                settings_strum_fast_ms=int(self._strum_fast_ms),
                settings_strum_slow_ms=int(self._strum_slow_ms),
                settings_strum_auto_fret_grace_ms=int(
                    self._strum_auto_fret_grace_ms
                ),
                settings_strum_silent_fret=bool(self._strum_silent_fret),
                settings_space_pedal_enabled=bool(self._space_pedal_enabled),
                settings_space_pedal_invert=bool(self._space_invert),
                settings_overlay_always_on_top=bool(self._overlay_always_on_top),
                settings_start_armed=bool(self._start_armed_pref),
                settings_sharps_as_flats=bool(self._sharps_as_flats),
                settings_manual_kb_rgb=bool(self._manual_kb_rgb),
                key_remaps=tuple(
                    (int(vk), key_remap_to_dict(r))
                    for vk, r in sorted(self._key_remaps.items())
                ),
                remap_upper_semitones=self._remap_octave_semitones(top=True),
                remap_lower_semitones=self._remap_octave_semitones(top=False),
                continuous_deadzone=float(self._continuous_deadzone),
                live_hall_max_raw=(
                    int(self._hall_analog.max_live_raw())
                    if self._hall_analog is not None
                    else 0
                ),
                live_aftertouch_max=max(self._last_aftertouch.values(), default=0),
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
        prev = self._key_ingest_last.get(token)
        if prev is not None and (now - prev[0]) < 0.03:
            return prev[1]
        ate = self._handle_key(vk, flags, is_up, device)
        self._key_ingest_last[token] = (now, ate)
        self._key_ingest_last.pop((token[0], not is_up_b), None)
        if is_up_b or vk not in (VK_MENU, VK_LMENU, VK_RMENU):
            self._reconcile_modifier_hold_from_keyboard()
        return ate

    def _reconcile_modifier_hold_from_keyboard(self) -> None:
        """Drop Alt holds when the OS key map says Alt is up (non-swallowed paths only).

        Armed Alt is swallowed, so it usually does not appear in ``GetKeyboardState``.
        In that case hook/raw ``_lalt`` / ``_swallow_lalt`` are the source of truth until
        an explicit key-up is processed.
        """
        if (not self._lalt and not self._ralt) or user32 is None:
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
        self._sync_overlay_down(vk, flags, is_up)
        self._track_toggle_modifiers(vk, flags, is_up)
        arm = self._handle_arm_chord_key(vk, flags, is_up, device)
        if arm is not None:
            return arm
        ov = self._handle_overlay_chord_key(vk, flags, is_up, device)
        if ov is not None:
            return ov
        if not self.enabled:
            return False
        remap_vk = canonical_modifier_vk(vk, flags) if vk in (VK_SHIFT, VK_CONTROL, VK_MENU) else vk
        if remap_vk in self._key_remaps:
            return self._handle_remapped_key(remap_vk, is_up, device)
        if vk in (VK_LWIN, VK_RWIN):
            return self._handle_win(vk, is_up)
        if vk == VK_ESCAPE:
            if self._scale_fun_keys_active():
                return self._handle_scale_fun_note(VK_ESCAPE, is_up, device)
            return self._handle_escape(is_up)
        if self._is_left_alt(vk, flags) or self._is_right_alt(vk, flags):
            return self._handle_alt(vk, flags, is_up)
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
        if (not self._lalt and not self._ralt) or user32 is None:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_LMENU) & 0x8000
            or user32.GetAsyncKeyState(VK_RMENU) & 0x8000
        )

    def _handle_function_key(self, vk: int, is_up: bool) -> bool:
        sf = self._scale_fun_keys_active()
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

    def _handle_arrow(self, vk: int, is_up: bool, device: int = 0) -> bool:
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
        return hall_cc_binding_from_config(
            block,
            vk,
            default_cc,
            vel_block,
            hall_rest_raw=self._hall_rest_raw,
            continuous_deadzone=self._continuous_deadzone,
        )

    @staticmethod
    def _hall_cc_value(binding: _HallCcBinding, value: int) -> int:
        return hall_cc_value(binding, value)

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

    def _trigger_freeze_cc(self) -> None:
        active = [
            b
            for b in self._hall_cc_bindings
            if b.is_remap_cc and b.mode == "continuous" and b.down
        ]
        if active:
            now = time.monotonic()
            until = now + (self._freeze_cc_grace_ms / 1000.0)
            for b in active:
                val = max(0, int(b.last_value)) if b.last_value >= 0 else 0
                b.frozen_value = val
                b.freeze_until = until
                b.freeze_armed_pickup = False
                if self.debug or self._hall_log:
                    self.on_status(f"  cc{b.cc_num} frozen={val}")
        else:
            for b in self._hall_cc_bindings:
                if (
                    b.is_remap_cc
                    and b.mode == "continuous"
                    and b.frozen_value is not None
                ):
                    b.frozen_value = None
                    b.freeze_until = 0.0
                    b.freeze_armed_pickup = False
                    self._send_hall_cc_value(b, 0)
                    b.last_value = -1
                    if self.debug or self._hall_log:
                        self.on_status(f"  cc{b.cc_num} unfrozen->0")

    def _handle_freeze_cc_binary(self, is_up: bool) -> None:
        new_down, pressed, _released = self._binary_group_edge(
            self._freeze_cc_vks, self._freeze_cc_down, is_up
        )
        self._freeze_cc_down = new_down
        if pressed:
            self._trigger_freeze_cc()

    def _poll_freeze_cc_he(self) -> None:
        if not self._freeze_cc_vks or not self._hall_reader_ready():
            return
        assert self._hall_analog is not None
        rel = self._effective_release_raw()
        if not self._freeze_cc_down:
            if self._he_switch_actuated_vk(self._freeze_cc_vks, self._hall_actuation_raw) is not None:
                self._freeze_cc_down = True
                self._trigger_freeze_cc()
            return
        if self._he_switch_actuated_vk(self._freeze_cc_vks, rel + 1) is None:
            self._freeze_cc_down = False

    def _is_strum_silent_fret_active(self) -> bool:
        return bool(
            self._strum_silent_fret
            or self._strum_fret_toggled
            or self._strum_fret_held
            or self._strum_down_active
            or time.monotonic() < self._strum_auto_fret_until
        )

    def _collect_strum_targets(self) -> list[tuple[tuple[int, int], int]]:
        by_key: dict[tuple[int, int], int] = {}
        for k, n in self._sustained.items():
            if not self._is_fixed_pitch_vk(k[1]):
                by_key[k] = n
        for k, n in self._held_notes.items():
            if not self._is_fixed_pitch_vk(k[1]):
                by_key[k] = n
        for k, n in self._fret_held_notes.items():
            if not self._is_fixed_pitch_vk(k[1]):
                by_key[k] = n
        for k, n in self._chord_phys_held.items():
            if not self._is_fixed_pitch_vk(k[1]):
                by_key[k] = n
        return list(by_key.items())

    def _fire_strum_step(self, step: StrumStep) -> None:
        key = step.key
        dev, vk = key
        note: int | None = None
        if key in self._fret_held_notes:
            note = self._fret_held_notes.pop(key)
        elif key in self._held_notes:
            note = self._held_notes.pop(key)
            self._last_aftertouch.pop(key, None)
            self._aftertouch_stroke.pop(key, None)
            self._aftertouch_note_released(vk, dev)
            self._note_off_key(key, note, ignore_runtime_error=True)
            self._release_converged_voices(key, ignore_runtime_error=True)
        elif key in self._sustained:
            note = self._sustained.pop(key)
            self._note_off_key(key, note, ignore_runtime_error=True)
            self._release_converged_voices(key, ignore_runtime_error=True)
        elif key in self._chord_phys_held:
            note = self._chord_phys_held[key]
        if note is None:
            return
        self._emit_new_note_on(
            vk,
            dev,
            note,
            step.velocity,
            discard_rearm=True,
            allow_glide_slide=False,
        )
        self._strum_sounding_keys.add(key)

    def _on_strum_key_released(self, vk: int) -> None:
        was_active = vk in self._strum_down_active
        self._strum_down_active.discard(vk)
        if self._strum_down_active:
            return
        if was_active:
            self._strum_auto_fret_until = (
                time.monotonic() + self._strum_auto_fret_grace_ms / 1000.0
            )
        self._strum_session = None
        for key in list(self._strum_sounding_keys):
            self._strum_sounding_keys.discard(key)
            dev, k_vk = key
            note = self._held_notes.pop(key, None)
            self._last_aftertouch.pop(key, None)
            self._aftertouch_stroke.pop(key, None)
            if note is not None:
                self._aftertouch_note_released(k_vk, dev)
                if self._hold_released_note(k_vk, dev):
                    self._sustained[key] = note
                else:
                    self._note_off_key(key, note, ignore_runtime_error=True)
                    self._release_converged_voices(key, ignore_runtime_error=True)
            if key in self._chord_phys_held:
                self._fret_held_notes[key] = self._chord_phys_held[key]

    def _step_strum_session(self, now: float) -> bool:
        sess = self._strum_session
        if sess is None:
            return False
        while sess.next_index < len(sess.steps):
            step = sess.steps[sess.next_index]
            if now + 0.0005 < step.fire_at:
                return True
            sess.next_index += 1
            self._fire_strum_step(step)
        self._strum_session = None
        return False

    def _ensure_strum_timer(self) -> None:
        if not self._strum_timer_running and self._strum_session is not None:
            self._strum_timer_running = True
            threading.Thread(target=self._run_strum_timer, daemon=True).start()

    def _run_strum_timer(self) -> None:
        while True:
            time.sleep(0.002)
            with self._lock:
                if not self._step_strum_session(time.monotonic()):
                    self._strum_timer_running = False
                    break

    def _trigger_strum(
        self,
        *,
        high_to_low: bool,
        vel: int,
        now: float | None = None,
    ) -> None:
        cur = time.monotonic() if now is None else now
        raw_targets = self._collect_strum_targets()
        if not raw_targets:
            self._strum_session = None
            return
        ordered = sort_strum_targets(raw_targets, high_to_low=high_to_low)
        step_ms = strum_step_ms_from_velocity(
            vel,
            fast_ms=self._strum_fast_ms,
            slow_ms=self._strum_slow_ms,
        )
        steps = build_strum_schedule(
            ordered,
            step_ms=step_ms,
            strum_vel=vel,
            now=cur,
        )
        self._strum_session = StrumSession(steps=steps)
        if self.debug or self._hall_log:
            direction = "down(hi->lo)" if high_to_low else "up(lo->hi)"
            self.on_status(
                f"  strum {direction} notes={[n for _, n in ordered]} vel={vel} step={step_ms:.1f}ms"
            )
        if self._step_strum_session(cur):
            self._ensure_strum_timer()

    def _poll_strum_he(self) -> None:
        if not self._hall_reader_ready() or self._hall_analog is None:
            return
        rel = self._effective_release_raw()
        for vk in self._strum_fret_vks:
            _t, raw, slot = self._hall_analog.read_travel_detail(vk)
            if slot < 0:
                continue
            remap = self._key_remaps.get(vk)
            latch = True if remap is None else bool(remap.latch)
            if raw <= rel:
                self._strum_fret_rearmed.add(vk)
                self._strum_fret_held.discard(vk)
            elif raw >= self._hall_actuation_raw and vk in self._strum_fret_rearmed:
                self._strum_fret_rearmed.discard(vk)
                self._strum_fret_held.add(vk)
                if latch:
                    self._strum_fret_toggled = not self._strum_fret_toggled

        strum_vks = self._strum_up_vks | self._strum_down_vks
        if not strum_vks:
            return
        for vk in strum_vks:
            _t, raw, slot = self._hall_analog.read_travel_detail(vk)
            if slot < 0:
                continue
            if raw <= rel:
                self._strum_rearmed.add(vk)
                if vk in self._strum_down_active:
                    self._on_strum_key_released(vk)
            elif raw >= self._hall_actuation_raw and vk in self._strum_rearmed:
                self._strum_rearmed.discard(vk)
                self._strum_down_active.add(vk)
                features = self._hall_analog.strike_features_for_vk(vk, self._strike_curve)
                vel = self._strike_midi_velocity(features)
                self._trigger_strum(
                    high_to_low=(vk in self._strum_down_vks),
                    vel=vel,
                )

    def _poll_hall_cc(self) -> None:
        if not self._hall_cc_bindings:
            return
        scale = self._hall_analog.travel_scale_max()
        now = time.monotonic()
        for binding in self._hall_cc_bindings:
            _travel, raw, slot = self._hall_analog.read_travel_detail(binding.vk)
            if binding.mode == "toggle":
                if slot < 0:
                    continue
                rel = self._effective_release_raw()
                if raw <= rel:
                    binding.toggle_rearmed = True
                    if binding.down:
                        hall_binding_release(binding, self._hall_analog)
                elif raw >= self._hall_actuation_raw and binding.toggle_rearmed:
                    binding.toggle_rearmed = False
                    self._hall_binding_set_down(binding)
                    binding.toggle_on = not binding.toggle_on
                    self._send_hall_cc_value(
                        binding, 127 if binding.toggle_on else 0
                    )
                continue
            if binding.mode == "momentary":
                if slot < 0:
                    continue
                rel = self._effective_release_raw()
                if not binding.down:
                    if raw >= self._hall_actuation_raw:
                        self._hall_binding_set_down(binding)
                        self._send_hall_cc_value(binding, 127)
                elif raw <= rel and not self._vk_physical_down(binding.vk):
                    hall_binding_release(binding, self._hall_analog)
                    self._send_hall_cc_value(binding, 0)
                continue
            effective_floor = binding.raw_min + binding.deadzone_raw
            if not binding.down:
                if (
                    binding.frozen_value is not None
                    and not binding.freeze_armed_pickup
                    and now >= binding.freeze_until
                    and raw <= self._hall_release_raw
                ):
                    binding.freeze_armed_pickup = True
                if slot >= 0 and raw > effective_floor and raw > self._hall_release_raw:
                    self._hall_binding_set_down(binding)
                    if binding.frozen_value is None:
                        binding.last_value = -1
                    if binding.vk == VK_SPACE and self._space_is_sustain_control():
                        self._space_cc_sustain_engaged = True
                        self._space_sustain_engaged = True
                else:
                    continue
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
            mapped, effective_floor = compute_cc_for_binding(
                binding, raw, self._hall_release_raw
            )
            if binding.frozen_value is not None:
                if now >= binding.freeze_until:
                    tol = self._freeze_cc_pickup_tolerance
                    if not binding.freeze_armed_pickup:
                        if abs(mapped - binding.frozen_value) > tol or raw <= self._hall_release_raw:
                            binding.freeze_armed_pickup = True
                    elif abs(mapped - binding.frozen_value) <= tol and raw > self._hall_release_raw:
                        binding.frozen_value = None
                        binding.freeze_until = 0.0
                        binding.freeze_armed_pickup = False
                        if binding.debug or self.debug or self._hall_log:
                            self.on_status(f"  cc{binding.cc_num} pickup={mapped}")
                if binding.frozen_value is not None:
                    if raw <= self._hall_release_raw and not self._vk_physical_down(binding.vk):
                        hall_binding_release(binding, self._hall_analog)
                    continue
            if binding.vk == VK_SPACE and self._space_is_sustain_control():
                self._update_space_cc_sustain_state(mapped)
            if mapped != binding.last_value:
                self._send_cc_binding(binding, mapped)
                binding.last_value = mapped
                if int(binding.cc_num) == 64:
                    self._on_sustain_cc_changed()
                if binding.debug or self.debug or self._hall_log:
                    span = max(1, max(scale, binding.stroke_peak) - effective_floor)
                    t = max(0.0, min(1.0, (raw - effective_floor) / float(span)))
                    self.on_status(
                        f"  cc{binding.cc_num} raw={raw} floor={effective_floor} "
                        f"peak={binding.stroke_peak} scale={scale} t={t:.3f}→{mapped}"
                        f"{' inv' if binding.invert else ''}"
                    )
            if raw <= self._hall_release_raw and not self._vk_physical_down(binding.vk):
                hall_binding_release(binding, self._hall_analog)
                if binding.vk == VK_SPACE and self._space_is_sustain_control():
                    self._space_cc_sustain_engaged = False
                    self._update_space_cc_sustain_state(0)
                if int(binding.cc_num) == 64:
                    self._on_sustain_cc_changed()

    def _apply_whammy_mpe_bend(self, signed_st: float) -> None:
        self._whammy_bend_st = float(signed_st)
        for key in list(self._held_notes) + list(self._sustained):
            ch = self._mpe.channel_for(key)
            if ch is None:
                continue
            base_st = self._voice_bend_st.get(key, 0.0)
            pb = semitones_to_pb(base_st + signed_st, self._mpe_pb_range)
            self.midi.pitch_bend(pb, ch)
        for extras in self._converged_voices.values():
            for _note, ch, alloc_key in extras:
                base_st = self._voice_bend_st.get(alloc_key, 0.0)
                pb = semitones_to_pb(base_st + signed_st, self._mpe_pb_range)
                self.midi.pitch_bend(pb, ch)

    def _emit_pitch_bend_targets(
        self,
        mpe_total_st: float,
        any_mpe_pb: bool,
        ch_totals: dict[int | None, tuple[float, float]],
    ) -> None:
        """Unified pitch-bend output for both HE and non-HE (MPE, dual-channel, or single-channel)."""
        if any_mpe_pb or abs(self._whammy_bend_st) > 1e-6:
            pitch = semitones_to_pb(mpe_total_st, self._mpe_pb_range)
            if abs(mpe_total_st - self._whammy_bend_st) > 1e-4 or pitch != self._last_pitch:
                self._pitch = float(pitch)
                self._apply_whammy_mpe_bend(mpe_total_st)
                self._last_pitch = pitch
        for target_ch, (total_st, pb_rng) in ch_totals.items():
            pitch = PITCH_CENTER if abs(total_st) < 1e-6 else semitones_to_pb(total_st, pb_rng)
            if pitch != self._last_pitch:
                self._pitch = float(pitch)
                channels = (
                    [target_ch]
                    if target_ch is not None
                    else (list(self.midi.channels) if self.dual_channel else [self._lead_channel()])
                )
                for ch in channels:
                    self.midi.pitch_bend(pitch, ch)
                self._last_pitch = pitch

    def _handle_binary_pitch_bend(self, vk: int, is_up: bool) -> None:
        bp = self._remap_pitch_by_vk.get(vk)
        if bp is None:
            return
        bp.down = not is_up
        mpe_total_st = 0.0
        any_mpe_pb = False
        ch_totals: dict[int | None, tuple[float, float]] = {}
        for b in self._hall_pitch_poll_order:
            if not b.down:
                continue
            signed_st = float(b.direction) * float(b.semitones)
            if self.mpe and b.channel is None:
                mpe_total_st += signed_st
                any_mpe_pb = True
            else:
                prev_st, prev_rng = ch_totals.get(b.channel, (0.0, 2.0))
                ch_totals[b.channel] = (prev_st + signed_st, max(prev_rng, float(b.semitones)))
        if bp.channel is not None or not (self.mpe and bp.channel is None):
            if bp.channel not in ch_totals and not (self.mpe and bp.channel is None):
                ch_totals[bp.channel] = (0.0, float(bp.semitones))
        self._emit_pitch_bend_targets(mpe_total_st, any_mpe_pb, ch_totals)
        bp.last_pitch = PITCH_CENTER if is_up else self._last_pitch

    def _poll_hall_pitch(self) -> None:
        if not self._hall_pitch_poll_order:
            return
        for pb in self._hall_pitch_poll_order:
            if pb.fixed_bend or pb.down:
                continue
            _t, pb_raw, pb_slot = self._hall_analog.read_travel_detail(pb.vk)
            pb_floor = pb.raw_min + pb.deadzone_raw
            if pb_slot >= 0 and pb_raw > pb_floor and pb_raw > self._hall_release_raw:
                self._hall_binding_set_down(pb)
                pb.last_pitch = -1

        mpe_total_st = 0.0
        any_mpe_pb = False
        ch_totals: dict[int | None, tuple[float, float]] = {}
        for binding in self._hall_pitch_poll_order:
            if not binding.down:
                continue
            is_mpe_whammy = self.mpe and binding.channel is None
            if binding.fixed_bend:
                signed_st = float(binding.direction) * float(binding.semitones)
            else:
                _travel, raw, slot = self._hall_analog.read_travel_detail(binding.vk)
                if slot < 0:
                    continue
                signed_st, _floor = compute_pitch_semitones_for_binding(
                    binding, raw, self._hall_release_raw
                )
                if raw <= self._hall_release_raw and not self._vk_physical_down(binding.vk):
                    hall_binding_release(binding, self._hall_analog)
            if is_mpe_whammy:
                mpe_total_st += signed_st
                any_mpe_pb = True
            else:
                ch = (
                    binding.channel
                    if binding.channel is not None
                    else self._lead_channel()
                )
                prev_st, prev_rng = ch_totals.get(ch, (0.0, 2.0))
                ch_totals[ch] = (
                    prev_st + signed_st,
                    max(prev_rng, float(binding.semitones)),
                )

        self._emit_pitch_bend_targets(mpe_total_st, any_mpe_pb, ch_totals)

    def _send_hall_cc_value(self, binding: _HallCcBinding, value: int) -> None:
        mapped = self._hall_cc_value(binding, value)
        if mapped == binding.last_value:
            return
        self._send_cc_binding(binding, mapped)
        binding.last_value = mapped

    def _send_hall_pitch_center(self, binding: _HallPitchBinding) -> None:
        if binding.last_pitch == PITCH_CENTER:
            return
        self._pitch = float(PITCH_CENTER)
        if self.mpe and binding.channel is None:
            self._apply_whammy_mpe_bend(0.0)
        else:
            ch = (
                binding.channel
                if binding.channel is not None
                else self._lead_channel()
            )
            self.midi.pitch_bend(PITCH_CENTER, ch)
        self._last_pitch = PITCH_CENTER
        binding.last_pitch = PITCH_CENTER

    def _hall_binding_set_down(self, binding: _HallCcBinding | _HallPitchBinding) -> None:
        hall_binding_set_down(binding, self._hall_analog)

    def _handle_hall_pitch(self, vk: int, is_up: bool) -> bool:
        binding = self._hall_pitch_for_vk(vk)
        if binding is None or not self._hall_reader_ready():
            return False
        if is_up:
            hall_binding_release(binding, self._hall_analog)
            if self._active_hall_pitch_binding() is not None:
                self._poll_hall_pitch()
            else:
                self._send_hall_pitch_center(binding)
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
            hall_binding_release(binding, self._hall_analog)
            if binding.frozen_value is None:
                self._send_hall_cc_value(binding, 0)
                binding.last_value = -1
            if vk == VK_SPACE and self._space_is_sustain_control():
                self._space_cc_sustain_engaged = False
                self._update_space_cc_sustain_state(0)
            if int(binding.cc_num) == 64:
                self._on_sustain_cc_changed()
            return True
        self._hall_binding_set_down(binding)
        if binding.frozen_value is None:
            binding.last_value = -1
        if vk == VK_SPACE and self._space_is_sustain_control():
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
                if not self.mpe:
                    if self.dual_channel:
                        self._emit_space_sustain()
                    else:
                        self.midi.sustain(
                            self._space_midi_sustain_active(),
                            self._space_sustain_channel(),
                        )
                self._sync_space_sustain_latch()
                self._flush_sustained_without_active_pedal()
            return True
        if self._space:
            return True
        self._space = True
        if not self.mpe:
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
        if self._is_latched_fixed_vk(vk):
            if is_up:
                self._latched_fixed_phys_down.discard(key)
                return True
            if key in self._latched_fixed_phys_down:
                return True
            self._latched_fixed_phys_down.add(key)
            if key in self._held_notes:
                self._toggle_off_latched_fixed_note(vk, device)
                return True
        if is_up:
            if self._hall_enabled and self._hall_analog is not None:
                self._hall_analog.set_key_pressed(vk, False)
            self._release_note_key(vk, device)
            return True
        if key in self._held_notes or key in self._fret_held_notes:
            if (
                key in self._held_notes
                and not self._is_fixed_pitch_vk(vk)
                and key not in self._chord_phys_held
                and key in self._strum_sounding_keys
                and self._is_strum_silent_fret_active()
            ):
                note = fixed_note if fixed_note is not None else self._note_for_vk(vk, device)
                if note is not None:
                    self._chord_phys_held[key] = note
                    self._fret_held_notes[key] = note
            return True
        if self._slide_session is not None and key in self._slide_session.targets and self._slide_session.targets[key].held:
            return
        if any(g.target_key == key and not g.is_converged for g in self._active_glides):
            return
        if any(p.key == key for p in self._glide_pending):
            return True
        note = fixed_note if fixed_note is not None else self._note_for_vk(vk, device)
        if note is None:
            return True
        if self._reattack_sustained(vk, device, note):
            return True
        if not self._is_fixed_pitch_vk(vk):
            self._chord_phys_held[key] = note
            if self._is_strum_silent_fret_active():
                if self._hall_enabled and self._hall_reader_ready() and self._hall_key_has_sensor(vk):
                    self._hall_analog.set_key_pressed(vk, True)
                self._fret_held_notes[key] = note
                return True
        if (
            self._hall_enabled
            and self._hall_reader_ready()
            and self._hall_key_has_sensor(vk)
        ):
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
        self._emit_new_note_on(vk, device, note, vel)
        return True
