"""Attack Shark RY5088 vendor HID analog reader (R85 HE board 3123, VID 3151 / PID 5029).

Wire protocol and device selection follow HallJoy's native Attack Shark backend
(AGPL-3.0 reference, not vendored in this repo):
  github.com/PashOK7/HallJoy  (local reference: keyboard/vendor/HallJoy)
  - attackshark_pro_diagnostic_model.h  (Request/Decode/Identity, 65-byte reports)
  - attackshark_pro_diagnostic.cpp      (Find 0xFFFF:0x0002, Exchange, Identify)
  - attackshark_pro_native_model.h      (board 3123 factory HID map)

Optional: only started when hall_effect.enabled is true in config. Close Attack Shark
web-driver tabs while this runs — they can block the vendor HID interface.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from typing import Any

from hid_usage_vk import hid_usage_to_vk
from ry5088_stream import (
    STREAM_REPORT_LEN,
    find_stream_pair,
    is_stream_control_descriptor,
    is_stream_input_descriptor,
    parse_stream_sample,
    stream_disable_request,
    stream_enable_request,
)
from travel_curve import raw_to_travel

REPORT_LEN = 65
VID_ATTACK_SHARK = 0x3151
PID_R85_HE = 0x5029
DEFAULT_BOARD_ID = 3123

# Factory HID usage per matrix slot (board 3123, R85 HE). Source: public RY5088 layout
# documented by HallJoy attackshark_pro_native_model (slot → USB keyboard usage).
_FACTORY_3123_HEAD: tuple[int, ...] = (
    41, 53, 43, 57, 225, 224, 58, 30, 20, 4, 0, 227, 59, 31, 26, 22, 29, 226, 60, 32,
    8, 7, 27, 0, 61, 33, 21, 9, 6, 0, 62, 34, 23, 10, 25, 0, 63, 35, 28, 11, 5, 44, 64,
    36, 24, 13, 17, 0, 65, 37, 12, 14, 16, 0, 66, 38, 18, 15, 54, 0, 67, 39, 19, 51, 55,
    1033, 68, 45, 47, 52, 56, 228, 69, 46, 48, 0, 229, 80, 0, 42, 49, 40, 82, 81, 0, 76,
    75, 78, 0, 79, 0,
)
FACTORY_3123: tuple[int, ...] = _FACTORY_3123_HEAD + (0,) * (128 - len(_FACTORY_3123_HEAD))
# Board 3123 fn matrix index 65 → page 2 (HallJoy sharkplay::Page schedule, no 4th page).
FN_PAGE_3123 = 65 // 32


def poll_page_index(cycle: int, fn_page: int = FN_PAGE_3123, *, fourth_page: bool = False) -> int:
    """Which 0xE5 page to request this cycle (matches attackshark_pro_native_model.h Page())."""
    if fourth_page:
        alt = 2 if fn_page == 1 else 1
        return (fn_page, 0, alt, 3)[cycle % 4]
    if cycle % 128 == 0:
        return 3
    other = 2 if fn_page == 1 else 1
    schedule = (fn_page, 0, 0, 0, 0, fn_page, other, other)
    return schedule[(cycle - 1) % 8]


def build_request(command: int, page: int = 0) -> bytearray:
    r = bytearray(REPORT_LEN)
    if command not in (0x8F, 0x80, 0xE5):
        return r
    if command == 0xE5 and page >= 4:
        return r
    r[1] = command & 0xFF
    if command == 0xE5:
        r[2], r[3], r[4] = 0xFE, 1, page & 0xFF
    total = sum(r[1:8]) & 0xFF
    r[8] = (255 - total) & 0xFF
    return r


def decode_page(report: bytes | bytearray) -> list[int] | None:
    if len(report) < REPORT_LEN or report[0] != 0:
        return None
    if report[1] == 0xE5 and report[2] == 0xFE and report[3] == 1:
        return None
    values: list[int] = []
    for i in range(32):
        lo = report[1 + i * 2]
        hi = report[2 + i * 2]
        v = lo | (hi << 8)
        if v > 4096:
            return None
        values.append(v)
    return values


def identity_from_report(report: bytes | bytearray) -> int:
    if len(report) < 6 or report[0] != 0 or report[1] != 0x8F:
        return 0
    return (
        report[2]
        | (report[3] << 8)
        | (report[4] << 16)
        | (report[5] << 24)
    )



class AttackSharkAnalogReader:
    """Background poller; safe to call read_travel from the hook thread."""

    def __init__(
        self,
        *,
        board_id: int = DEFAULT_BOARD_ID,
        vid: int = VID_ATTACK_SHARK,
        pid: int = PID_R85_HE,
        poll_interval_ms: float = 2.0,
        travel_max_raw: int = 4096,
        exchange_delay_ms: int = 1,
        factory: tuple[int, ...] | None = None,
        log: bool = False,
        motion_rest_raw: int = 12,
        release_raw: int = 8,
        actuation_raw: int = 80,
        input_mode: str = "auto",
    ) -> None:
        self.board_id = board_id
        self.vid = vid
        self.pid = pid
        self.poll_interval_s = max(0.0, float(poll_interval_ms) / 1000.0)
        self.travel_max_raw = max(0, int(travel_max_raw))
        self.exchange_delay_ms = max(0, int(exchange_delay_ms))
        self._log = log
        self._motion_rest_raw = max(1, int(motion_rest_raw))
        self._release_raw = max(0, min(int(release_raw), self._motion_rest_raw))
        self._actuation_raw = max(1, int(actuation_raw))
        self._fn_page = FN_PAGE_3123
        fac = factory if factory is not None else FACTORY_3123
        self._factory = fac
        self._vk_to_slot: dict[int, int] = {}
        for slot, usage in enumerate(fac):
            if not usage:
                continue
            vk = hid_usage_to_vk(usage)
            if vk is not None:
                self._vk_to_slot[vk] = slot
        self._travel_by_vk: dict[int, float] = {}
        self._latest_raw = [0] * 128
        self._motion_t0: list[float] = [0.0] * 128
        self._motion_peak_raw = [0] * 128
        self._stroke_peak_raw = [0] * 128
        self._slot_peak_raw = [0] * 128
        self._raw_history: list[list[tuple[float, int]]] = [[] for _ in range(128)]
        self._key_down_slots: set[int] = set()
        self._stats: dict[str, int] = {
            "cycles": 0,
            "decode_ok": 0,
            "exchange_fail": 0,
            "max_raw": 0,
            "echo_skips": 0,
            "stream_ok": 0,
            "stream_bad": 0,
        }
        self._stats_lock = threading.Lock()
        self._log_last = 0.0
        self._log_last_stream_ok = 0
        self._state_lock = threading.Lock()
        self._vendor_io_lock = threading.Lock()
        self._flash_pause = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._handle: int | None = None
        self._ready = False
        self._error: str | None = None
        self._identity = 0
        self._input_mode = str(input_mode).strip().lower()
        if self._input_mode not in ("feature", "stream", "auto"):
            self._input_mode = "auto"
        self._input_backend = "feature"
        self._stream_hint: str | None = None

    @property
    def input_backend(self) -> str:
        return self._input_backend

    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def identity(self) -> int:
        return self._identity

    def vendor_hid_handle(self) -> int | None:
        """Open vendor control handle used for feature reports (stream or poll)."""
        if not self._ready or self._handle is None or self._handle == -1:
            return None
        return int(self._handle)

    def with_vendor_io(self, fn):  # type: ignore[no-untyped-def]
        """Run ``fn(handle, set_feature)`` with exclusive vendor SetFeature (no poll pause for whole fn)."""
        h = self.vendor_hid_handle()
        if h is None:
            raise RuntimeError("vendor HID not ready")

        def guarded_set_feature(handle: int, request: bytearray) -> bool:
            return self.vendor_set_feature(handle, request)

        return fn(h, guarded_set_feature)

    def vendor_set_feature(self, handle: int, request: bytearray) -> bool:
        """One SetFeature while hall poll is briefly paused (USERPIC / LEDPARAM)."""
        self._flash_pause.set()
        try:
            with self._vendor_io_lock:
                return _set_feature_report(handle, request, pre_sleep=False)
        finally:
            self._flash_pause.clear()

    def read_per_key_led_mode(self) -> int | None:
        """GET_LEDPARAM round-trip; None if unreadable."""
        from ry5088_light import build_get_ledparam_request, parse_led_mode_gen2

        h = self.vendor_hid_handle()
        if h is None:
            return None
        req = build_get_ledparam_request()
        reply = bytearray(REPORT_LEN)
        self._flash_pause.set()
        try:
            with self._vendor_io_lock:
                if not _set_feature_report(h, req, pre_sleep=False):
                    return None
                if not _get_feature_report(h, reply):
                    return None
        finally:
            self._flash_pause.clear()
        return parse_led_mode_gen2(reply)

    def read_travel(self, vk: int) -> float:
        """Return travel 0..1, or -1.0 if unknown / reader not ready."""
        if not self._ready:
            return -1.0
        with self._state_lock:
            t = self._travel_by_vk.get(vk)
        if t is None:
            return -1.0
        return t

    def read_travel_detail(self, vk: int) -> tuple[float, int, int]:
        """(travel 0..1 or -1, raw ADC or -1, matrix slot or -1)."""
        if not self._ready:
            return (-1.0, -1, -1)
        slot = self._vk_to_slot.get(vk, -1)
        if slot < 0:
            return (-1.0, -1, -1)
        with self._state_lock:
            raw = self._latest_raw[slot]
            travel = self._travel_by_vk.get(vk, -1.0)
        return (travel, raw, slot)

    def slot_peak_raw(self, slot: int) -> int:
        if slot < 0 or slot >= 128:
            return 0
        with self._state_lock:
            return int(self._slot_peak_raw[slot])

    def stroke_peak_raw(self, slot: int) -> int:
        if slot < 0 or slot >= 128:
            return 0
        with self._state_lock:
            return int(self._stroke_peak_raw[slot])

    def travel_scale_max(self) -> int:
        return self._travel_scale()

    def slot_for_vk(self, vk: int) -> int:
        return self._vk_to_slot.get(vk, -1)

    def _travel_scale(self) -> int:
        with self._stats_lock:
            mr = int(self._stats["max_raw"])
        observed = max(mr + 40, 256)
        if self.travel_max_raw <= 0 or self.travel_max_raw > observed * 2:
            return observed
        return max(observed, self.travel_max_raw)

    def strike_features_for_vk(self, vk: int, config: Any) -> Any:
        """Compute strike metrics; see ``strike_estimators.StrikeFeatures``."""
        from strike_estimators import estimate_strike

        travel, raw_inst, slot = self.read_travel_detail(vk)
        if slot < 0:
            from strike_estimators import StrikeFeatures

            return StrikeFeatures(
                velocity=1,
                delta_raw=0.0,
                window_ms=0.0,
                speed_raw_per_ms=0.0,
                raw_peak=-1,
                travel=-1.0,
                v_stroke=0.0,
                v_peak=0.0,
            )
        curve = getattr(config, "curve", config)
        settings = getattr(config, "estimator", None)
        if settings is None:
            from strike_estimators import StrikeEstimatorSettings

            settings = StrikeEstimatorSettings()
        now = time.monotonic()
        scale = self._travel_scale()
        with self._state_lock:
            history = list(self._raw_history[slot])
            motion_t0 = self._motion_t0[slot]
            stroke_peak = int(self._stroke_peak_raw[slot])
        if not history:
            history = [(now, raw_inst)]
        return estimate_strike(
            samples=history,
            now=now,
            raw_inst=raw_inst,
            motion_t0=motion_t0,
            motion_rest_raw=self._motion_rest_raw,
            stroke_peak_raw=stroke_peak,
            scale=scale,
            curve=curve,
            settings=settings,
        )

    def strike_velocity_for_vk(
        self,
        vk: int,
        curve: Any,
    ) -> tuple[int, float, float, float, int, float]:
        """(velocity, delta_raw, window_ms, speed_raw_per_ms, raw_peak, travel)."""
        return self.strike_features_for_vk(vk, curve).legacy_tuple()

    def set_key_pressed(self, vk: int, pressed: bool) -> None:
        slot = self._vk_to_slot.get(vk, -1)
        if slot < 0:
            return
        with self._state_lock:
            if pressed:
                self._key_down_slots.add(slot)
                self._stroke_peak_raw[slot] = max(
                    self._latest_raw[slot],
                    self._stroke_peak_raw[slot],
                )
            else:
                self._key_down_slots.discard(slot)
                self._stroke_peak_raw[slot] = 0
                if self._latest_raw[slot] <= self._release_raw:
                    self._raw_history[slot].clear()

    def clear_motion_for_vk(self, vk: int) -> None:
        self.set_key_pressed(vk, False)

    def motion_vks(self, limit: int = 8) -> list[tuple[int, int, float, float]]:
        """VKs with raw above rest: (vk, raw, travel, motion_ms)."""
        if not self._ready:
            return []
        now = time.monotonic()
        out: list[tuple[int, int, float, float]] = []
        with self._state_lock:
            for vk, slot in self._vk_to_slot.items():
                raw = self._latest_raw[slot]
                if raw <= self._motion_rest_raw:
                    continue
                travel = self._travel_by_vk.get(vk, 0.0)
                t0 = self._motion_t0[slot]
                motion_ms = (now - t0) * 1000.0 if t0 > 0 else 0.0
                out.append((vk, raw, travel, motion_ms))
                if len(out) >= limit:
                    break
        return out

    def _append_raw_history(self, latest: list[int], now: float) -> None:
        max_len = 48
        for slot in range(128):
            raw = latest[slot]
            hist = self._raw_history[slot]
            if hist and hist[-1][1] == raw and (now - hist[-1][0]) < 0.0005:
                continue
            hist.append((now, raw))
            if len(hist) > max_len:
                del hist[: len(hist) - max_len]
            if slot in self._key_down_slots and raw > self._stroke_peak_raw[slot]:
                self._stroke_peak_raw[slot] = raw

    def _update_motion_tracking(self, latest: list[int], now: float) -> None:
        rest = self._motion_rest_raw
        release = self._release_raw
        for slot in range(128):
            raw = latest[slot]
            if raw <= release and slot not in self._key_down_slots:
                self._motion_t0[slot] = 0.0
                self._motion_peak_raw[slot] = 0
            elif raw <= rest and slot not in self._key_down_slots:
                self._motion_t0[slot] = 0.0
                self._motion_peak_raw[slot] = 0
            elif self._motion_t0[slot] <= 0.0 and raw > rest:
                self._motion_t0[slot] = now
                self._motion_peak_raw[slot] = raw
            elif raw > self._motion_peak_raw[slot]:
                self._motion_peak_raw[slot] = raw

    def stats_snapshot(self) -> dict[str, int]:
        with self._stats_lock:
            return dict(self._stats)

    def start(self) -> bool:
        if sys.platform != "win32":
            self._error = "Hall-effect reader requires Windows"
            return False
        if self._thread and self._thread.is_alive():
            return self._ready
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="attackshark-analog", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self._ready or self._error:
                break
            time.sleep(0.05)
        return self._ready

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._close_handle()
        self._ready = False

    def _close_handle(self) -> None:
        if self._handle is not None and self._handle != -1:
            kernel32.CloseHandle(self._handle)
        self._handle = None

    def _publish_travel(self, latest: list[int], now: float) -> None:
        scale_max = self._travel_scale()
        by_vk: dict[int, float] = {}
        for vk, slot in self._vk_to_slot.items():
            by_vk[vk] = raw_to_travel(latest[slot], scale_max)
        with self._state_lock:
            for slot in range(128):
                if latest[slot] > self._slot_peak_raw[slot]:
                    self._slot_peak_raw[slot] = latest[slot]
            self._append_raw_history(latest, now)
            self._update_motion_tracking(latest, now)
            self._latest_raw = list(latest)
            self._travel_by_vk = by_vk

    def _run_feature_poll(self, h: int) -> None:
        self._input_backend = "feature"
        self._ready = True
        cycle = 0
        previous_page: int | None = None
        latest = [0] * 128
        delay = self.exchange_delay_ms
        while not self._stop.is_set():
            if self._flash_pause.is_set():
                time.sleep(0.02)
                continue
            page = poll_page_index(cycle, self._fn_page)
            reply = bytearray(REPORT_LEN)
            with self._vendor_io_lock:
                if previous_page is not None and page != previous_page:
                    discard = bytearray(REPORT_LEN)
                    _exchange(h, 0xE5, page, discard, delay)
                ok = _exchange(h, 0xE5, page, reply, delay)
            if not ok:
                with self._stats_lock:
                    self._stats["exchange_fail"] += 1
            elif reply[1] == 0xE5 and reply[2] == 0xFE and reply[3] == 1:
                with self._stats_lock:
                    self._stats["echo_skips"] += 1
            else:
                values = decode_page(reply)
                if values is not None:
                    base = page * 32
                    with self._stats_lock:
                        self._stats["decode_ok"] += 1
                        self._stats["last_page"] = page
                    for i, raw in enumerate(values):
                        slot = base + i
                        if slot < 128:
                            latest[slot] = raw
                    with self._stats_lock:
                        mr = max(values) if values else 0
                        if mr > self._stats["max_raw"]:
                            self._stats["max_raw"] = mr
                elif self._log and cycle < 20:
                    head = bytes(reply[:12]).hex()
                    print(f"he decode_fail page={page} head={head}", flush=True)
            previous_page = page
            cycle += 1
            with self._stats_lock:
                self._stats["cycles"] += 1
            now = time.monotonic()
            self._publish_travel(latest, now)
            if self._log:
                now = time.monotonic()
                if now - self._log_last >= 1.0:
                    self._log_last = now
                    st = self.stats_snapshot()
                    print(
                        f"he poll backend=feature cycles={st['cycles']} decode_ok={st['decode_ok']} "
                        f"max_raw={st['max_raw']} echo={st['echo_skips']} "
                        f"xfail={st['exchange_fail']} page={st.get('last_page', -1)}",
                        flush=True,
                    )
            if self.poll_interval_s > 0:
                time.sleep(self.poll_interval_s)

    def _run_stream_backend(self) -> bool:
        if sys.platform != "win32":
            self._stream_hint = "not_windows"
            return False
        rows, _stats = _scan_hid_collections(self.vid, self.pid)
        pair = find_stream_pair(rows, self.vid, self.pid)
        if pair is None:
            self._stream_hint = (
                "no vendor stream pair (ffff:0002 control + ffff:0001 input); "
                "run --list-hid"
            )
            return False
        control = _open_device(pair.control_path)
        if control is None:
            self._stream_hint = "stream control open failed (close web driver / HallJoy?)"
            return False
        self._handle = control
        if not self._identify(control):
            self._stream_hint = self._error or "stream identity failed"
            self._close_handle()
            return False
        input_h = _open_stream_input(pair.input_path)
        if input_h is None:
            self._stream_hint = "stream input open failed"
            self._close_handle()
            return False
        stream_en_ok = _set_feature_report(control, stream_enable_request())
        if not stream_en_ok:
            _close_handle(input_h)
            self._stream_hint = "stream enable (0x1b) SetFeature failed"
            self._close_handle()
            return False
        self._input_backend = "stream"
        self._ready = True
        latest = [0] * 128
        log_last = 0.0
        try:
            while not self._stop.is_set():
                chunk, ok = _read_stream_report(input_h, timeout_ms=1000)
                if not ok:
                    with self._stats_lock:
                        self._stats["stream_bad"] += 1
                    continue
                if len(chunk) == STREAM_REPORT_LEN and chunk[0] == 5 and chunk[1] != 0x1B:
                    continue
                parsed = parse_stream_sample(chunk)
                if parsed is None:
                    with self._stats_lock:
                        self._stats["stream_bad"] += 1
                    continue
                slot, raw = parsed
                if slot < 128:
                    latest[slot] = raw
                    with self._stats_lock:
                        self._stats["stream_ok"] += 1
                        self._stats["cycles"] += 1
                        if raw > self._stats["max_raw"]:
                            self._stats["max_raw"] = raw
                now = time.monotonic()
                self._publish_travel(latest, now)
                if self._log:
                    if now - log_last >= 1.0:
                        log_last = now
                        st = self.stats_snapshot()
                        ok = int(st.get("stream_ok", 0))
                        stream_hz = ok - self._log_last_stream_ok
                        self._log_last_stream_ok = ok
                        print(
                            f"he stream backend=stream ok={ok} bad={st['stream_bad']} "
                            f"stream_hz≈{stream_hz} max_raw={st['max_raw']}",
                            flush=True,
                        )
        finally:
            _set_feature_report(control, stream_disable_request())
            _close_handle(input_h)
            self._close_handle()
        return True

    def _run(self) -> None:
        try:
            if self._input_mode in ("stream", "auto"):
                if self._run_stream_backend():
                    return
                if self._input_mode == "stream":
                    self._error = self._stream_hint or "stream input failed"
                    if self._log and self._stream_hint:
                        print(f"he stream unavailable: {self._stream_hint}", flush=True)
                    return
            path, hint = _find_device_path(self.vid, self.pid)
            if not path:
                self._error = hint or (
                    f"No vendor HID interface for {self.vid:04x}:{self.pid:04x}"
                )
                return
            h = _open_device(path)
            if h is None:
                self._error = "Could not open Attack Shark vendor HID (close web driver?)"
                return
            self._handle = h
            if not self._identify(h):
                if not self._error:
                    self._error = (
                        f"Board identity mismatch (got {self._identity}, "
                        f"want {self.board_id}). Close Attack Shark web driver and retry."
                    )
                self._close_handle()
                return
            self._run_feature_poll(h)
        except Exception as exc:  # noqa: BLE001
            self._error = str(exc)
        finally:
            self._close_handle()
            self._ready = False

    def _identify(self, h: int) -> bool:
        last_reply = bytearray(REPORT_LEN)
        for _ in range(3):
            a = bytearray(REPORT_LEN)
            b = bytearray(REPORT_LEN)
            if not _exchange(h, 0x8F, 0, a, 10) or not _exchange(h, 0x8F, 0, b, 10):
                time.sleep(0.05)
                continue
            last_reply[:] = a
            id_a = identity_from_report(a)
            id_b = identity_from_report(b)
            if id_a and id_a == id_b:
                self._identity = id_a
                return id_a == self.board_id
        self._identity = identity_from_report(last_reply)
        if self._identity == 0 and any(last_reply):
            b = bytes(last_reply[:16]).hex()
            self._error = (
                f"Board identity mismatch (got 0, want {self.board_id}); "
                f"first bytes={b}. Wrong HID interface or web driver still open?"
            )
        return False


def from_config(cfg: dict[str, Any] | None) -> AttackSharkAnalogReader | None:
    block = dict(cfg or {})
    if not block.get("enabled", False):
        return None
    return AttackSharkAnalogReader(
        board_id=int(block.get("board_id", DEFAULT_BOARD_ID)),
        vid=int(block.get("vid", VID_ATTACK_SHARK)),
        pid=int(block.get("pid", PID_R85_HE)),
        poll_interval_ms=float(block.get("poll_interval_ms", 0)),
        travel_max_raw=int(block.get("travel_max_raw", 0)),
        exchange_delay_ms=int(block.get("exchange_delay_ms", 0)),
        log=bool(block.get("log", False)),
        motion_rest_raw=int(block.get("rest_raw", 12)),
        release_raw=int(block.get("release_raw", 8)),
        actuation_raw=int(block.get("actuation_raw", 80)),
        input_mode=str(block.get("input_mode", "auto")),
    )


# --- Windows HID (setupapi + hid.dll) ---

if sys.platform == "win32":
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    hid = ctypes.WinDLL("hid", use_last_error=True)

    DIGCF_PRESENT = 0x2
    DIGCF_DEVICEINTERFACE = 0x10
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x1
    FILE_SHARE_WRITE = 0x2
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    ERROR_IO_PENDING = 997
    WAIT_OBJECT_0 = 0
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_ulonglong),
            ("InternalHigh", ctypes.c_ulonglong),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", wintypes.BYTE * 8),
        ]

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("InterfaceClassGuid", GUID),
            ("Flags", wintypes.DWORD),
            ("Reserved", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class SP_DEVICE_INTERFACE_DETAIL_DATA_W(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("DevicePath", wintypes.WCHAR * 1)]

    # SetupDiGetDeviceInterfaceDetailW: cbSize is 8 on 64-bit Windows (MS docs), not sizeof(struct).
    _DETAIL_CB_SIZE = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
    _DEVICE_PATH_OFFSET = ctypes.sizeof(wintypes.DWORD)

    setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID),
        wintypes.LPCWSTR,
        wintypes.HWND,
        wintypes.DWORD,
    ]
    setupapi.SetupDiGetClassDevsW.restype = wintypes.HANDLE
    setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.POINTER(GUID),
        wintypes.DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ]
    setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
    setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]
    setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    class HIDD_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Size", wintypes.ULONG),
            ("VendorID", wintypes.USHORT),
            ("ProductID", wintypes.USHORT),
            ("VersionNumber", wintypes.USHORT),
        ]

    class HIDP_CAPS(ctypes.Structure):
        _fields_ = [
            ("Usage", wintypes.USHORT),
            ("UsagePage", wintypes.USHORT),
            ("Reserved", wintypes.USHORT * 17),
            ("NumberLinkCollectionNodes", wintypes.USHORT),
            ("NumberInputButtonCaps", wintypes.USHORT),
            ("NumberInputValueCaps", wintypes.USHORT),
            ("NumberInputDataIndices", wintypes.USHORT),
            ("NumberOutputButtonCaps", wintypes.USHORT),
            ("NumberOutputValueCaps", wintypes.USHORT),
            ("NumberOutputDataIndices", wintypes.USHORT),
            ("NumberFeatureButtonCaps", wintypes.USHORT),
            ("NumberFeatureValueCaps", wintypes.USHORT),
            ("NumberFeatureDataIndices", wintypes.USHORT),
            ("InputReportByteLength", wintypes.USHORT),
            ("OutputReportByteLength", wintypes.USHORT),
            ("FeatureReportByteLength", wintypes.USHORT),
        ]

    hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    hid.HidD_GetAttributes.restype = wintypes.BOOL
    hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    hid.HidD_GetPreparsedData.restype = wintypes.BOOL
    hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.ULONG]
    hid.HidD_SetFeature.restype = wintypes.BOOL
    hid.HidD_GetFeature.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.ULONG]
    hid.HidD_GetFeature.restype = wintypes.BOOL
    if hasattr(hid, "HidD_SetNumInputBuffers"):
        hid.HidD_SetNumInputBuffers.argtypes = [wintypes.HANDLE, wintypes.ULONG]
        hid.HidD_SetNumInputBuffers.restype = wintypes.BOOL
    if hasattr(hid, "HidD_FlushQueue"):
        hid.HidD_FlushQueue.argtypes = [wintypes.HANDLE]
        hid.HidD_FlushQueue.restype = wintypes.BOOL
    hid.HidD_GetProductString.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.ULONG]
    hid.HidD_GetProductString.restype = wintypes.BOOL
    hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    hid.HidP_GetCaps.restype = wintypes.ULONG

    HIDP_STATUS_SUCCESS = 0x00110000
    USAGE_PAGE_VENDOR = 0xFFFF
    USAGE_PAGES_VENDOR = (0xFFFF, 0xFF00)
    VENDOR_USAGE_ANALOG = 2

    def _hid_caps(handle: int) -> HIDP_CAPS | None:
        prep = ctypes.c_void_p()
        if not hid.HidD_GetPreparsedData(handle, ctypes.byref(prep)):
            return None
        caps = HIDP_CAPS()
        try:
            if hid.HidP_GetCaps(prep, ctypes.byref(caps)) != HIDP_STATUS_SUCCESS:
                return None
            return caps
        finally:
            hid.HidD_FreePreparsedData(prep)

    def _is_receiver_name(handle: int) -> bool:
        buf = (ctypes.c_wchar * 256)()
        if not hid.HidD_GetProductString(handle, buf, ctypes.sizeof(buf)):
            return False
        name = str(buf.value).lower()
        return "receiver" in name or "dongle" in name

    def _path_from_detail_buf(buf: ctypes.Array) -> str:
        return ctypes.wstring_at(ctypes.addressof(buf) + _DEVICE_PATH_OFFSET)

    def _collection_reject_reason(
        *,
        receiver: bool,
        product_id: int,
        target_pid: int,
        usage_page: int,
        usage: int,
        feature_len: int,
    ) -> str | None:
        if receiver:
            return "receiver"
        if product_id != target_pid:
            return "non_target_pid"
        if usage_page not in USAGE_PAGES_VENDOR:
            return "usage_page"
        if usage != VENDOR_USAGE_ANALOG:
            return "usage"
        # Windows often reports FeatureReportByteLength 0 or 1 here; RY5088 still uses 65-byte reports.
        return None

    def _scan_hid_collections(
        target_vid: int,
        target_pid: int,
        *,
        path_must_contain: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Mirror HallJoy attackshark_pro_diagnostic.cpp Find() inventory."""
        stats = {
            "vendor_collections": 0,
            "metadata_errors": 0,
            "rejected": 0,
            "eligible": 0,
        }
        rows: list[dict[str, Any]] = []
        guid = GUID()
        hid.HidD_GetHidGuid(ctypes.byref(guid))
        dev_info = setupapi.SetupDiGetClassDevsW(
            ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
        )
        if dev_info == INVALID_HANDLE_VALUE:
            return rows, {**stats, "inventory_failed": 1}
        needle = (path_must_contain or f"vid_{target_vid:04x}&pid_").lower()
        try:
            iface = SP_DEVICE_INTERFACE_DATA()
            iface.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            index = 0
            while index < 512 and setupapi.SetupDiEnumDeviceInterfaces(
                dev_info, None, ctypes.byref(guid), index, ctypes.byref(iface)
            ):
                index += 1
                needed = wintypes.DWORD(0)
                setupapi.SetupDiGetDeviceInterfaceDetailW(
                    dev_info, ctypes.byref(iface), None, 0, ctypes.byref(needed), None
                )
                size = needed.value
                min_detail = ctypes.sizeof(SP_DEVICE_INTERFACE_DETAIL_DATA_W)
                if size < min_detail or size > 65536:
                    continue
                buf = (ctypes.c_byte * size)()
                detail = SP_DEVICE_INTERFACE_DETAIL_DATA_W.from_buffer(buf)
                detail.cbSize = _DETAIL_CB_SIZE
                if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                    dev_info,
                    ctypes.byref(iface),
                    ctypes.byref(detail),
                    size,
                    None,
                    None,
                ):
                    stats["metadata_errors"] += 1
                    continue
                path = _path_from_detail_buf(buf)
                low = path.lower()
                if needle not in low:
                    continue
                stats["vendor_collections"] += 1
                meta = kernel32.CreateFileW(
                    ctypes.c_wchar_p(path),
                    0,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    0,
                    None,
                )
                if meta == INVALID_HANDLE_VALUE:
                    stats["metadata_errors"] += 1
                    rows.append(
                        {
                            "ordinal": index - 1,
                            "path": path,
                            "open_ok": False,
                            "reject": "metadata_open_failed",
                        }
                    )
                    continue
                attrs = HIDD_ATTRIBUTES()
                attrs.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
                if not hid.HidD_GetAttributes(meta, ctypes.byref(attrs)):
                    kernel32.CloseHandle(meta)
                    stats["metadata_errors"] += 1
                    rows.append({"ordinal": index - 1, "path": path, "open_ok": True, "reject": "attributes_failed"})
                    continue
                if attrs.VendorID != target_vid:
                    kernel32.CloseHandle(meta)
                    continue
                caps = _hid_caps(meta)
                receiver = _is_receiver_name(meta)
                kernel32.CloseHandle(meta)
                if caps is None:
                    stats["metadata_errors"] += 1
                    rows.append(
                        {
                            "ordinal": index - 1,
                            "path": path,
                            "vid": attrs.VendorID,
                            "pid": attrs.ProductID,
                            "open_ok": True,
                            "reject": "caps_failed",
                        }
                    )
                    continue
                reason = _collection_reject_reason(
                    receiver=receiver,
                    product_id=attrs.ProductID,
                    target_pid=target_pid,
                    usage_page=int(caps.UsagePage),
                    usage=int(caps.Usage),
                    feature_len=int(caps.FeatureReportByteLength),
                )
                row: dict[str, Any] = {
                    "ordinal": index - 1,
                    "path": path,
                    "vid": attrs.VendorID,
                    "pid": attrs.ProductID,
                    "bcd": attrs.VersionNumber,
                    "usage_page": caps.UsagePage,
                    "usage": caps.Usage,
                    "in_len": caps.InputReportByteLength,
                    "out_len": caps.OutputReportByteLength,
                    "feature_len": caps.FeatureReportByteLength,
                    "receiver": receiver,
                    "reject": reason,
                }
                rows.append(row)
                if reason:
                    stats["rejected"] += 1
                else:
                    stats["eligible"] += 1
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(dev_info)
        return rows, stats

    def _find_device_path(vid: int, pid: int) -> tuple[str | None, str | None]:
        """Return (device path, error hint). Path is vendor analog interface only."""
        rows, stats = _scan_hid_collections(vid, pid)
        eligible = [r for r in rows if r.get("reject") is None and r.get("path")]
        if not eligible:
            hint_parts = [
                f"No HID collection {USAGE_PAGE_VENDOR:04x}:{VENDOR_USAGE_ANALOG} "
                f"with {REPORT_LEN}-byte feature reports for pid {pid:04x}."
            ]
            if stats.get("vendor_collections", 0) == 0:
                hint_parts.append(
                    f"No Attack Shark HID paths matched vid_{vid:04x}&pid_ (keyboard plugged in?)"
                )
            else:
                hint_parts.append(
                    f"Found {stats['vendor_collections']} Attack Shark interface(s); "
                    f"{stats['rejected']} rejected, {stats['metadata_errors']} metadata errors."
                )
                for r in rows:
                    if r.get("reject"):
                        hint_parts.append(
                            f"  pid={int(r.get('pid') or 0):04x} "
                            f"usage={int(r.get('usage_page') or 0):04x}:{int(r.get('usage') or 0):04x} "
                            f"feature={r.get('feature_len', '?')} → {r['reject']}"
                        )
            hint_parts.append("Run: py -3 attackshark_analog.py --list-hid")
            hint_parts.append("Close Attack Shark web driver / HallJoy if they hold the vendor interface.")
            return None, " ".join(hint_parts)
        eligible.sort(key=lambda r: int(r.get("usage") or 0), reverse=True)
        return str(eligible[0]["path"]), None

    def _open_device(path: str) -> int | None:
        path_w = ctypes.c_wchar_p(path)
        for access, share in (
            (GENERIC_READ | GENERIC_WRITE, 0),
            (GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE),
            (0, FILE_SHARE_READ | FILE_SHARE_WRITE),
        ):
            h = kernel32.CreateFileW(path_w, access, share, None, OPEN_EXISTING, 0, None)
            if h != INVALID_HANDLE_VALUE:
                return h
        return None

    def _exchange(h: int, command: int, page: int, reply: bytearray, delay_ms: int) -> bool:
        req = build_request(command, page)
        delay = max(0, int(delay_ms))
        if delay:
            time.sleep(delay / 1000.0)
        buf = (ctypes.c_ubyte * REPORT_LEN).from_buffer(req)
        if not hid.HidD_SetFeature(h, buf, REPORT_LEN):
            return False
        if delay:
            time.sleep(delay / 1000.0)
        reply_buf = (ctypes.c_ubyte * REPORT_LEN).from_buffer(reply)
        for i in range(REPORT_LEN):
            reply[i] = 0xFF
        reply[0] = 0
        if not hid.HidD_GetFeature(h, reply_buf, REPORT_LEN):
            return False
        return True

    def _get_feature_report(h: int, reply: bytearray) -> bool:
        reply_buf = (ctypes.c_ubyte * REPORT_LEN).from_buffer(reply)
        for i in range(REPORT_LEN):
            reply[i] = 0xFF
        reply[0] = 0
        return bool(hid.HidD_GetFeature(h, reply_buf, REPORT_LEN))

    def _set_feature_report(h: int, request: bytearray, *, pre_sleep: bool = True) -> bool:
        if pre_sleep:
            time.sleep(0.01)
        buf = (ctypes.c_ubyte * len(request)).from_buffer(request)
        return bool(hid.HidD_SetFeature(h, buf, len(request)))

    def _close_h(handle: int | None) -> None:
        if handle is not None and handle != INVALID_HANDLE_VALUE:
            kernel32.CloseHandle(handle)

    def _open_stream_input(path: str) -> int | None:
        h = kernel32.CreateFileW(
            ctypes.c_wchar_p(path),
            GENERIC_READ,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            FILE_FLAG_OVERLAPPED,
            None,
        )
        if h == INVALID_HANDLE_VALUE:
            return None
        if hasattr(hid, "HidD_SetNumInputBuffers"):
            hid.HidD_SetNumInputBuffers(h, 128)
        if hasattr(hid, "HidD_FlushQueue"):
            hid.HidD_FlushQueue(h)
        return h

    def _read_stream_report(h: int, timeout_ms: int = 1000) -> tuple[bytes, bool]:
        buf = (ctypes.c_ubyte * STREAM_REPORT_LEN)()
        ov = OVERLAPPED()
        ov.hEvent = kernel32.CreateEventW(None, True, False, None)
        if not ov.hEvent:
            return b"", False
        try:
            nread = wintypes.DWORD(0)
            ok = kernel32.ReadFile(
                h,
                buf,
                STREAM_REPORT_LEN,
                ctypes.byref(nread),
                ctypes.byref(ov),
            )
            if not ok and ctypes.get_last_error() != ERROR_IO_PENDING:
                return b"", False
            if kernel32.WaitForSingleObject(ov.hEvent, timeout_ms) != WAIT_OBJECT_0:
                kernel32.CancelIoEx(h, ctypes.byref(ov))
                kernel32.WaitForSingleObject(ov.hEvent, 5000)
                return b"", False
            transferred = wintypes.DWORD(0)
            if not kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(transferred), False):
                return b"", False
            n = int(transferred.value)
            return bytes(buf[:n]), n > 0
        finally:
            kernel32.CloseHandle(ov.hEvent)

else:

    def _find_device_path(vid: int, pid: int) -> tuple[str | None, str | None]:
        return None, None

    def _open_device(path: str) -> int | None:
        return None

    def _exchange(h: int, command: int, page: int, reply: bytearray, delay_ms: int) -> bool:
        return False

    def _get_feature_report(h: int, reply: bytearray) -> bool:
        return False

    def _set_feature_report(h: int, request: bytearray, *, pre_sleep: bool = True) -> bool:
        return False

    def _close_h(handle: int | None) -> None:
        return None

    def _open_stream_input(path: str) -> int | None:
        return None

    def _read_stream_report(h: int, timeout_ms: int = 1000) -> tuple[bytes, bool]:
        return b"", False


def _list_hid_main() -> int:
    if sys.platform != "win32":
        print("Requires Windows.", file=sys.stderr)
        return 1
    reader = AttackSharkAnalogReader()
    rows, stats = _scan_hid_collections(reader.vid, reader.pid)  # type: ignore[name-defined]
    print(
        f"inventory eligible={stats.get('eligible', 0)} "
        f"vendor_collections={stats.get('vendor_collections', 0)} "
        f"metadata_errors={stats.get('metadata_errors', 0)} "
        f"rejected={stats.get('rejected', 0)}"
    )
    for r in rows:
        if r.get("reject") == "metadata_open_failed":
            print(f"ordinal={r['ordinal']} metadata_open_failed path={r['path'][:80]}...")
            continue
        if "usage_page" not in r:
            print(f"ordinal={r['ordinal']} {r.get('reject', '?')} path={r.get('path', '')[:80]}")
            continue
        mark = "ELIGIBLE" if r.get("reject") is None else f"reject={r['reject']}"
        if is_stream_control_descriptor(
            usage_page=int(r["usage_page"]),
            usage=int(r["usage"]),
            feature_len=int(r.get("feature_len") or 0),
            receiver=bool(r.get("receiver")),
        ):
            mark = f"stream_control+{mark}"
        elif is_stream_input_descriptor(
            usage_page=int(r["usage_page"]),
            usage=int(r["usage"]),
            in_len=int(r["in_len"]),
            receiver=bool(r.get("receiver")),
        ):
            mark = f"stream_input (read {STREAM_REPORT_LEN}B; caps in={r['in_len']})"
        print(
            f"descriptor vid={r['vid']:04x} pid={r['pid']:04x} bcd={r['bcd']:04x} "
            f"usage={r['usage_page']:04x}:{r['usage']:04x} "
            f"in={r['in_len']} out={r['out_len']} feature={r['feature_len']} "
            f"receiver={1 if r.get('receiver') else 0} [{mark}]"
        )
    pair = find_stream_pair(rows, reader.vid, reader.pid)
    if pair:
        print(
            "stream_pair=OK "
            f"(ffff:0002 control + ffff:0001 input; try --probe-stream)"
        )
    else:
        print("stream_pair=missing (need vendor usage ffff:0002 and ffff:0001 on same PID)")
    return 0 if stats.get("eligible") else 1


def _probe_stream_main() -> int:
    if sys.platform != "win32":
        print("Requires Windows.", file=sys.stderr)
        return 1
    reader = AttackSharkAnalogReader(input_mode="stream", log=True)
    print(
        f"Stream probe {reader.vid:04x}:{reader.pid:04x} board {reader.board_id} "
        f"(5s, press keys)..."
    )
    if not reader.start():
        print(f"Failed: {reader.error}", file=sys.stderr)
        if reader._stream_hint:
            print(f"Hint: {reader._stream_hint}", file=sys.stderr)
        return 1
    print(f"OK backend={reader.input_backend} identity={reader.identity}")
    time.sleep(5.0)
    st = reader.stats_snapshot()
    ok = int(st.get("stream_ok", 0))
    print(
        f"stream_ok={ok} stream_bad={st.get('stream_bad', 0)} "
        f"stream_samples_per_s≈{ok / 5.0:.0f} (5s total; hammer keys for a real rate) "
        f"max_raw={st.get('max_raw', 0)}"
    )
    reader.stop()
    return 0 if st.get("stream_ok", 0) > 0 else 2


def _probe_main() -> int:
    if sys.platform != "win32":
        print("Probe requires Windows.", file=sys.stderr)
        return 1
    reader = AttackSharkAnalogReader()
    print(f"Opening {reader.vid:04x}:{reader.pid:04x}, expect board {reader.board_id}...")
    if not reader.start():
        print(f"Failed: {reader.error}", file=sys.stderr)
        return 1
    print(f"OK identity={reader.identity} backend={reader.input_backend}")
    time.sleep(0.3)
    for name, vk in (("A", 0x41), ("S", 0x53), ("D", 0x44), ("Delete", 0x2E)):
        t = reader.read_travel(vk)
        print(f"  vk {name} travel={t:.3f}" if t >= 0 else f"  vk {name} travel=(none)")
    reader.stop()
    return 0


def _bench_key_main(argv: list[str | None] | None = None) -> int:
    """Measure poll Hz + one key's raw updates; compare hook-time read vs short follow-up."""
    if sys.platform != "win32":
        print("bench-key requires Windows.", file=sys.stderr)
        return 1
    args = [a for a in (argv or sys.argv)[1:] if a]
    vk = 0x31
    seconds = 10.0
    i = 0
    while i < len(args):
        if args[i] in ("--vk", "--bench-key") and i + 1 < len(args):
            vk = int(args[i + 1], 0)
            i += 2
        elif args[i] == "--seconds" and i + 1 < len(args):
            seconds = float(args[i + 1])
            i += 2
        elif args[i].startswith("0x") or args[i].isdigit():
            vk = int(args[i], 0)
            i += 1
        else:
            i += 1

    use_ll_hook = "--use-hook" in args
    args = [a for a in args if a != "--use-hook"]

    from hall_poll_model import slot_refresh_hz

    reader = AttackSharkAnalogReader(log=False)
    slot = reader.slot_for_vk(vk)
    if slot < 0:
        print(f"vk=0x{vk:02x} not in factory map", file=sys.stderr)
        return 1

    predicted_hz = slot_refresh_hz(
        slot,
        exchange_delay_ms=reader.exchange_delay_ms,
        poll_interval_ms=reader.poll_interval_s * 1000.0,
    )
    print(
        f"bench vk=0x{vk:02x} slot={slot} page={slot // 32} "
        f"predicted_page_refresh_hz≈{predicted_hz:.1f} "
        f"(exchange_delay_ms={reader.exchange_delay_ms})"
    )
    print(f"Press and hold that key hard for {seconds:.0f}s (release between presses). Ctrl+C to quit early.")
    print(
        "Digital key timing: GetAsyncKeyState edges"
        + (" + LL hook (--use-hook)" if use_ll_hook else " (pass --use-hook to compare LL hook)")
        + ".\n"
    )

    key_down_hits: list[dict[str, float | int]] = []
    pending_downs: list[dict[str, float | int | bool]] = []
    hook_handle = None
    hook_proc_ref = None
    hook_box: list[int | None] = [None]
    user32 = None
    wintypes = None
    actuation_raw = 120
    rest_raw = 12
    last_down_record_t = 0.0
    down_debounce_s = 0.25
    peak_track_s = 0.050

    def _queue_key_down_edge() -> None:
        nonlocal last_down_record_t
        now = time.monotonic()
        if now - last_down_record_t < down_debounce_s:
            return
        last_down_record_t = now
        _travel, raw_now, _slot = reader.read_travel_detail(vk)
        pending_downs.append(
            {
                "raw_at_down": raw_now,
                "peak_20ms": raw_now,
                "t_act": now,
                "finalized": False,
            }
        )

    def _finalize_pending_downs(now: float) -> None:
        for p in pending_downs:
            if p["finalized"]:
                continue
            _t, r, _s = reader.read_travel_detail(vk)
            p["peak_20ms"] = max(int(p["peak_20ms"]), r)
            if now - float(p["t_act"]) >= peak_track_s:
                p["finalized"] = True
                key_down_hits.append(
                    {
                        "raw_at_down": int(p["raw_at_down"]),
                        "peak_20ms": int(p["peak_20ms"]),
                        "t_act": float(p["t_act"]),
                    }
                )

    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes as _wintypes

        wintypes = _wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.CallNextHookEx.argtypes = [
            wintypes.HHOOK,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        WH_KEYBOARD_LL = 13
        WM_KEYDOWN = 0x100
        WM_SYSKEYDOWN = 0x104
        HC_ACTION = 0
        LLKHF_UP = 0x80

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        def _call_next(nCode, wParam, lParam):
            h = hook_box[0]
            if h:
                return user32.CallNextHookEx(h, nCode, wParam, lParam)
            return 0

        @ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        def _hook_proc_safe(nCode, wParam, lParam):
            if nCode == HC_ACTION and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if int(info.vkCode) == vk and not (int(info.flags) & LLKHF_UP):
                    _queue_key_down_edge()
            return _call_next(nCode, wParam, lParam)

        hook_proc_ref = _hook_proc_safe

    if not reader.start():
        print(f"Failed: {reader.error}", file=sys.stderr)
        return 1

    if user32 is not None and hook_proc_ref is not None and use_ll_hook:
        hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_proc_ref, None, 0)
        if not hook_handle:
            hook_handle = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL,
                hook_proc_ref,
                wintypes.HANDLE(0),
                0,
            )
        hook_box[0] = hook_handle
        if not hook_handle:
            err = ctypes.get_last_error()
            print(
                f"Note: LL hook not installed (Win32 error {err}). "
                "Using GetAsyncKeyState for digital key-down timing.",
                file=sys.stderr,
            )

    t0 = time.monotonic()
    end = t0 + seconds
    last_cycles = 0
    last_raw = -1
    raw_changes = 0
    change_gaps_ms: list[float] = []
    last_change_t: float | None = None
    max_raw_seen = 0
    msg_last = t0
    stroke_events: list[tuple[str, int, int]] = []
    active_changes = 0
    active_t0: float | None = None
    key_was_down = False

    try:
        while time.monotonic() < end:
            if user32 is not None and hook_handle:
                msg = wintypes.MSG()
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))

            if user32 is not None and not hook_handle:
                key_down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if key_down and not key_was_down:
                    _queue_key_down_edge()
                key_was_down = key_down

            now_loop = time.monotonic()
            _finalize_pending_downs(now_loop)

            _tr, raw, _sl = reader.read_travel_detail(vk)
            if raw > max_raw_seen:
                max_raw_seen = raw
            if last_raw >= 0 and raw != last_raw:
                if last_raw <= rest_raw and raw > rest_raw:
                    stroke_events.append(("motion", last_raw, raw))
                    active_t0 = time.monotonic()
                if last_raw < actuation_raw <= raw:
                    stroke_events.append(("cross_actuation", last_raw, raw))
                    try:
                        from strike_velocity import HallStrikeConfig

                        bench_cfg = HallStrikeConfig.from_dict(
                            {},
                            hall={"actuation_raw": actuation_raw},
                        )
                        feat = reader.strike_features_for_vk(vk, bench_cfg)
                        print(
                            f"  strike cross raw={raw} vel={feat.velocity}{feat.log_suffix()}",
                            flush=True,
                        )
                    except Exception as exc:
                        print(f"  strike cross raw={raw} (features failed: {exc})", flush=True)
                if raw <= rest_raw and last_raw > rest_raw:
                    if active_t0 is not None:
                        active_changes += 1
                    active_t0 = None
            if raw != last_raw:
                raw_changes += 1
                now = time.monotonic()
                if last_change_t is not None:
                    change_gaps_ms.append((now - last_change_t) * 1000.0)
                last_change_t = now
                last_raw = raw
            elif last_raw < 0:
                last_raw = raw

            now = time.monotonic()
            if now - msg_last >= 1.0:
                msg_last = now
                st = reader.stats_snapshot()
                cycles = st.get("cycles", 0)
                d_cycles = cycles - last_cycles
                last_cycles = cycles
                elapsed = now - t0
                print(
                    f"  poll cycles/s≈{d_cycles:.0f} total_cycles={cycles} "
                    f"max_raw={st.get('max_raw', 0)} slot_raw={raw} "
                    f"raw_changes={raw_changes} key_down_samples={len(key_down_hits)}",
                    flush=True,
                )
            time.sleep(0.002)
    finally:
        reader.stop()
        if user32 is not None and hook_handle:
            user32.UnhookWindowsHookEx(hook_handle)

    _finalize_pending_downs(time.monotonic() + 1.0)

    elapsed = max(0.001, time.monotonic() - t0)
    st = reader.stats_snapshot()
    cycles_per_s = st.get("cycles", 0) / elapsed
    changes_per_s = raw_changes / elapsed
    gap_mean = sum(change_gaps_ms) / len(change_gaps_ms) if change_gaps_ms else 0.0
    gap_max = max(change_gaps_ms) if change_gaps_ms else 0.0

    print("\n--- summary ---")
    print(f"duration_s={elapsed:.1f} poll_cycles/s={cycles_per_s:.1f} decode_ok={st.get('decode_ok', 0)}")
    print(
        f"vk=0x{vk:02x} slot={slot} raw_value_changes={raw_changes} "
        f"changes/s={changes_per_s:.1f} gap_mean_ms={gap_mean:.1f} gap_max_ms={gap_max:.1f} "
        f"max_raw_seen={max_raw_seen}"
    )
    print(f"predicted_page_refresh_hz≈{predicted_hz:.1f} (analytic, page {slot // 32})")

    crosses = [e for e in stroke_events if e[0] == "cross_actuation"]
    motions = [e for e in stroke_events if e[0] == "motion"]
    if motions or crosses:
        print(
            f"poll_strokes motion_starts={len(motions)} cross_actuation_raw>={actuation_raw}: "
            f"{len(crosses)}"
        )
        for label, lo, hi in stroke_events[:12]:
            print(f"  {label} {lo}→{hi}")
        zero_cross = sum(1 for _l, lo, hi in crosses if lo <= rest_raw)
        print(
            f"cross_actuation from rest (prev<={rest_raw}): {zero_cross}/{len(crosses)} "
            "(if many 0→N jumps, vendor raw updates in big steps; hook may fire between polls)"
        )
    elif max_raw_seen > actuation_raw:
        print("slot reached high raw but no cross_actuation edges logged (check actuation_raw)")
    elif max_raw_seen <= rest_raw:
        print("no press detected on this slot — max_raw_seen at rest")

    if cycles_per_s >= 50 and max_raw_seen > 400:
        print(
            "\nConclusion: poll rate is adequate (~{:.0f} cycles/s). Slot analog reaches ~{} "
            "when pressed. Min velocity in main.py is not from slow polling; it is from "
            "sampling at Windows key-down (often before cache shows rise) or strike_window "
            "missing prior samples. Prefer raw threshold note-on in poll_hall.".format(
                cycles_per_s, max_raw_seen
            )
        )

    down_hits = key_down_hits
    if down_hits:
        zeros_at_down = sum(1 for h in down_hits if h["raw_at_down"] <= rest_raw)
        peaks_higher = sum(
            1
            for h in down_hits
            if h["peak_20ms"] > max(int(h["raw_at_down"]), rest_raw) + 40
        )
        src = "LL hook" if hook_handle else "GetAsyncKeyState"
        print(f"digital_keydowns ({src})={len(down_hits)} raw_at_down<={rest_raw}: {zeros_at_down}/{len(down_hits)}")
        print(f"peak within 20ms beat down read by >40 raw: {peaks_higher}/{len(down_hits)}")
        for n, h in enumerate(down_hits[:8]):
            print(f"  down#{n + 1} raw@down={h['raw_at_down']} peak_20ms={h['peak_20ms']}")
        if zeros_at_down > len(down_hits) // 2 and peaks_higher > len(down_hits) // 2:
            print(
                "\nConfirmed: Windows digital key-down usually sees stale/zero vendor raw; "
                "travel appears within ~20ms. main.py should trigger note-on on raw threshold, "
                "not on hook key-down."
            )
    elif max_raw_seen > actuation_raw:
        print(
            "No digital key-down edges captured — hold the bench vk key (`1` for 0x31) "
            "so GetAsyncKeyState fires."
        )

    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--probe-stream":
        raise SystemExit(_probe_stream_main())
    if len(sys.argv) > 1 and sys.argv[1] == "--probe":
        raise SystemExit(_probe_main())
    if len(sys.argv) > 1 and sys.argv[1] == "--list-hid":
        raise SystemExit(_list_hid_main())
    if len(sys.argv) > 1 and sys.argv[1] == "--bench-key":
        raise SystemExit(_bench_key_main())
    print(
        "Usage: py -3 attackshark_analog.py --probe | --probe-stream | --list-hid | "
        "--bench-key [0x31] [--seconds 10] [--use-hook]"
    )
