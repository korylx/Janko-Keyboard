"""Background scale-light uploads to R85 HE (debounced)."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

from ry5088_light import (
    FlashPace,
    format_upload_timing,
    needs_per_key_mode_activation,
    write_per_key_gen2,
)
from scale_modes import parse_tonic
from scale_rgb import (
    build_scale_rgb_blob,
    parse_rgb_triple,
    COLOR_IN,
    COLOR_OUT,
    COLOR_REMAP_META,
    COLOR_REMAP_MIDI,
    COLOR_TONIC,
)

if TYPE_CHECKING:
    from attackshark_analog import AttackSharkAnalogReader
    from hook import KeyboardController

_log = logging.getLogger(__name__)

DEFAULT_DEBOUNCE_MS = 400
DEFAULT_FLASH_COOLDOWN_MS = 10_000
DEFAULT_PAGE_GAP_MS = 100
DEFAULT_SETTLE_MS = 2_000
FLASH_FAIL_BACKOFF_S = 30.0


def flash_pace_from_config(cfg: dict[str, Any]) -> FlashPace:
    return FlashPace(
        page_gap_s=max(0.0, int(cfg.get("flash_page_gap_ms", DEFAULT_PAGE_GAP_MS)) / 1000.0),
        settle_s=max(0.0, int(cfg.get("flash_settle_ms", DEFAULT_SETTLE_MS)) / 1000.0),
    )


class ScaleLightWorker:
    def __init__(
        self,
        reader: AttackSharkAnalogReader | None,
        controller: KeyboardController,
        cfg: dict[str, Any],
    ) -> None:
        self._reader = reader
        self._controller = controller
        self._cfg = dict(cfg or {})
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._debounce_s = max(0.0, int(self._cfg.get("debounce_ms", DEFAULT_DEBOUNCE_MS)) / 1000.0)
        self._flash_cooldown_s = max(
            0.0, int(self._cfg.get("flash_cooldown_ms", DEFAULT_FLASH_COOLDOWN_MS)) / 1000.0
        )
        self._pace = flash_pace_from_config(self._cfg)
        self._timing_log = bool(self._cfg.get("timing_log", False))
        self._flash_allowed_at = 0.0
        self._last_request = 0.0
        self._pending = False
        self._uploading = False
        self._request_gen = 0
        self._last_blob_hash: bytes | None = None
        self._thread = threading.Thread(target=self._run, name="scale-light", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def is_compatible(self) -> bool:
        return (
            self._reader is not None
            and bool(self._reader.ready)
            and self._reader.vendor_hid_handle() is not None
        )

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=12.0)

    def request_refresh(self, *, force: bool = False) -> None:
        if force:
            self._last_blob_hash = None
        self._request_gen += 1
        self._last_request = time.monotonic()
        self._pending = True
        self._wake.set()

    def _ready_to_upload(self, now: float) -> bool:
        if not self._pending or self._uploading or self._stop.is_set():
            return False
        if now - self._last_request < self._debounce_s:
            return False
        if now < self._flash_allowed_at:
            return False
        return True

    def _next_wake_at(self, now: float) -> float:
        targets: list[float] = []
        if self._pending:
            targets.append(self._last_request + self._debounce_s)
        if self._flash_allowed_at:
            targets.append(self._flash_allowed_at)
        if not targets:
            return now
        return max(targets)

    def _wait_status(self, now: float) -> str:
        debounce_left = self._last_request + self._debounce_s - now
        if debounce_left > 0.05:
            return f"scale light: debounce {debounce_left:.1f}s"
        cooldown_left = self._flash_allowed_at - now
        if cooldown_left > 0.05:
            return f"scale light: cooldown {cooldown_left:.1f}s"
        return "scale light: queued…"

    def _params_fingerprint(self, params: dict[str, Any]) -> tuple[Any, ...]:
        return (
            params.get("enabled"),
            params.get("layout"),
            params.get("root_note"),
            params.get("tonic_pc"),
            params.get("mode"),
            params.get("transpose"),
            params.get("bottom_rows_semitones"),
            params.get("scale_fun_keys"),
            params.get("true_janko"),
            tuple(sorted((int(k), str(v)) for k, v in (params.get("key_remaps") or {}).items())),
        )

    def _do_upload(self) -> tuple[bool, bool]:
        """Return (success, needs_follow_up)."""
        upload_gen = self._request_gen
        request_at = self._last_request
        params = self._controller.scale_light_params()
        if self._reader is None or not self._reader.ready:
            self._controller.set_scale_light_message("scale light: no HE reader")
            return False, False

        h = self._reader.vendor_hid_handle()
        if h is None:
            self._controller.set_scale_light_message("scale light: no HE reader")
            return False, False

        colors_cfg = self._cfg.get("colors") if isinstance(self._cfg.get("colors"), dict) else {}
        color_in = parse_rgb_triple(colors_cfg.get("in"), COLOR_IN)
        color_out = parse_rgb_triple(colors_cfg.get("out"), COLOR_OUT)
        color_tonic = parse_rgb_triple(colors_cfg.get("tonic"), COLOR_TONIC)
        color_remap_midi = parse_rgb_triple(colors_cfg.get("remap_midi"), COLOR_REMAP_MIDI)
        color_remap_meta = parse_rgb_triple(colors_cfg.get("remap_meta"), COLOR_REMAP_META)
        blob = build_scale_rgb_blob(
            layout=str(params["layout"]),
            root_note=int(params["root_note"]),
            tonic_pc=int(params["tonic_pc"]),
            mode=str(params["mode"]),
            transpose=int(params["transpose"]),
            bottom_rows_semitones=int(params["bottom_rows_semitones"]),
            color_in=color_in,
            color_out=color_out,
            color_tonic=color_tonic,
            color_remap_midi=color_remap_midi,
            color_remap_meta=color_remap_meta,
            scale_fun_keys=bool(params.get("scale_fun_keys")),
            true_janko=bool(params.get("true_janko")),
            key_remaps=params.get("key_remaps"),
        )
        blob_hash = hashlib.sha256(bytes(blob)).digest()
        fp_at_start = self._params_fingerprint(params)
        if blob_hash == self._last_blob_hash:
            self._controller.set_scale_light_message("")
            stale = upload_gen != self._request_gen
            needs_follow_up = stale or self._last_request > request_at
            return True, needs_follow_up

        now = time.monotonic()
        self._flash_allowed_at = now + self._flash_cooldown_s
        self._controller.set_scale_light_message("scale light: uploading…")
        self._uploading = True
        try:
            mode = self._reader.read_per_key_led_mode()
            activate = needs_per_key_mode_activation(mode)

            def send(pkt: bytearray) -> bool:
                return self._reader.vendor_set_feature(h, pkt)

            on_phase: Callable[[str, float], None] | None = None
            if self._timing_log:

                def on_phase(phase: str, seconds: float) -> None:
                    _log.info("scale_light %s %.3fs", phase, seconds)

            timing = write_per_key_gen2(
                send,
                blob,
                activate=activate,
                pace=self._pace,
                on_phase=on_phase,
            )
            if self._timing_log or _log.isEnabledFor(logging.DEBUG):
                _log.info("scale_light upload %s", format_upload_timing(timing))
            self._last_blob_hash = blob_hash

            params_after = self._controller.scale_light_params()
            stale = (
                upload_gen != self._request_gen
                or self._params_fingerprint(params_after) != fp_at_start
            )
            needs_follow_up = stale or self._last_request > request_at
            if not needs_follow_up:
                self._controller.set_scale_light_message("")
            return True, needs_follow_up
        except Exception as exc:  # noqa: BLE001
            self._flash_allowed_at = time.monotonic() + FLASH_FAIL_BACKOFF_S
            self._controller.set_scale_light_message(f"scale light: {exc}")
            return False, bool(self._pending)
        finally:
            self._uploading = False

    def _run(self) -> None:
        while not self._stop.is_set():
            now = time.monotonic()
            if self._pending and not self._uploading:
                if self._ready_to_upload(now):
                    self._pending = False
                    _ok, follow_up = self._do_upload()
                    if follow_up and not self._stop.is_set():
                        self._pending = True
                else:
                    self._controller.set_scale_light_message(self._wait_status(now))
            timeout = 0.25
            if self._pending and not self._uploading:
                wake_at = self._next_wake_at(time.monotonic())
                timeout = max(0.05, min(0.25, wake_at - time.monotonic()))
            self._wake.wait(timeout=timeout)
            self._wake.clear()


def parse_scale_light_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    block = dict(cfg or {})
    tonic = block.get("tonic", 0)
    if isinstance(tonic, str):
        tonic_pc = parse_tonic(tonic)
    else:
        tonic_pc = int(tonic) % 12
    return {
        "enabled": bool(block.get("enabled", False)),
        "mode": str(block.get("mode", "ionian")),
        "tonic_pc": tonic_pc,
    }


def scale_light_from_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Full config block with parsed tonic and timing defaults."""
    raw = dict(cfg or {}) if isinstance(cfg, dict) else {}
    parsed = parse_scale_light_config(raw)
    raw["tonic_pc"] = parsed["tonic_pc"]
    raw["enabled"] = parsed["enabled"]
    raw["mode"] = parsed["mode"]
    raw.setdefault("debounce_ms", DEFAULT_DEBOUNCE_MS)
    raw.setdefault("flash_cooldown_ms", DEFAULT_FLASH_COOLDOWN_MS)
    raw.setdefault("flash_page_gap_ms", DEFAULT_PAGE_GAP_MS)
    raw.setdefault("flash_settle_ms", DEFAULT_SETTLE_MS)
    raw.setdefault("timing_log", False)
    return raw