"""Low-level keyboard hook: notes, sustain, velocity Alts, Ctrl+Shift+arm toggle."""

from __future__ import annotations

import copy
import ctypes
import sys
import threading
import time

import hook_clock
from collections import deque
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from aftertouch_channel import (
    AftertouchStroke,
    MpeChannelAllocator,
    _AftertouchStroke,
    last_held_key_in_order,
)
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


from hook_expression import ExpressionMixin
from hook_hall import HallMixin
from hook_input import InputMixin
from hook_notes import NotesMixin
from hook_overlay import OverlayMixin
from hook_remap import RemapMixin


class KeyboardController(
    InputMixin,
    RemapMixin,
    NotesMixin,
    HallMixin,
    ExpressionMixin,
    OverlayMixin,
):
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
        self._aftertouch_stroke: dict[tuple[int, int], AftertouchStroke] = {}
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

    def set_key_remaps(self, remaps: dict[int, KeyRemap]) -> None:
        self.apply_key_remaps(remaps)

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

    def ingest_key(
        self, vk: int, is_up: bool, *, flags: int = 0, device: int = 0
    ) -> bool:
        """Public key entry used by the hook, raw input, and tests."""
        with self._lock:
            return self._ingest_key(int(vk), int(flags), bool(is_up), int(device))

    def advance_ms(self, ms: float) -> None:
        """Advance the shared clock and run timed glide, slide, and strum steps."""
        hook_clock.advance(ms)
        now = hook_clock.monotonic()
        with self._lock:
            if self._strum_session is not None:
                self._step_strum_session(now)
            self._step_active_glides(now)
            sess = self._slide_session
            if sess is not None and sess.timed_active:
                elapsed = now - sess.timed_t0
                t = min(1.0, elapsed / max(0.01, sess.timed_duration_s))
                self._apply_chord_slide_progress(t)
                if t >= 1.0:
                    sess.timed_active = False
                    self._finish_chord_slide_session()

    def settings_stroke_max_ms(self) -> float:
        return float(self._strike_curve.estimator.stroke_max_ms)

    def poll_hall(self) -> None:
        if not self._hall_reader_ready():
            return
        with self._lock:
            self._poll_hall_locked()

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

    def _alt_held_for_f_key(self) -> bool:
        if self._lalt or self._ralt:
            return True
        if (not self._lalt and not self._ralt) or user32 is None:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_LMENU) & 0x8000
            or user32.GetAsyncKeyState(VK_RMENU) & 0x8000
        )

