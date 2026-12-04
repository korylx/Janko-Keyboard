"""Gen2 per-key RGB (USERPIC + mode 13), ported from sharkfin."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from typing import Callable

from attackshark_analog import REPORT_LEN

SET_USERPIC = 0x0C
SET_LEDPARAM = 0x07
GET_LEDPARAM = 0x87
PER_KEY_MODE = 13
BULK_SENTINEL = 0xFF

FLASH_PAGE_GAP_S = 0.1
FLASH_SETTLE_S = 2.0

GEN2_RGB_BYTES = 378


@dataclass(frozen=True)
class FlashPace:
    page_gap_s: float = FLASH_PAGE_GAP_S
    settle_s: float = FLASH_SETTLE_S


@dataclass(frozen=True)
class UploadTiming:
    pages_s: float
    settle_s: float
    mode_s: float
    total_s: float
    page_count: int
    mode_sent: bool


def _bit7(buf: bytearray, sum_start: int, sum_end: int, ck_index: int) -> None:
    total = sum(buf[sum_start:sum_end]) & 0xFF
    buf[ck_index] = (0xFF - total) & 0xFF


def _bit8(buf: bytearray, sum_start: int, sum_end: int, ck_index: int) -> None:
    total = sum(buf[sum_start:sum_end]) & 0xFF
    buf[ck_index] = (0xFF - total) & 0xFF


def gen2_userpic_packet(pattern_slot: int, page: int, chunk: bytes, is_last: bool) -> bytearray:
    """65-byte Windows feature report (report ID 0, sharkfin gen2 shape shifted +1)."""
    buf = bytearray(REPORT_LEN)
    buf[0] = 0
    buf[1] = SET_USERPIC
    buf[2] = pattern_slot & 0xFF
    buf[3] = BULK_SENTINEL
    buf[4] = page & 0xFF
    buf[5] = len(chunk) & 0xFF
    buf[6] = 1 if is_last else 0
    buf[7] = 0
    _bit7(buf, 1, 8, 8)
    data_start = 9
    buf[data_start : data_start + len(chunk)] = chunk
    return buf


def gen2_userpic_packets(pattern_slot: int, blob: bytes | bytearray) -> list[bytearray]:
    data = bytes(blob[:GEN2_RGB_BYTES])
    pages: list[bytearray] = []
    chunks = [data[i : i + 56] for i in range(0, len(data), 56)]
    last_page = len(chunks) - 1
    for page, chunk in enumerate(chunks):
        pages.append(gen2_userpic_packet(pattern_slot, page, chunk, page == last_page))
    return pages


def set_led_per_key_mode_packet(
    *,
    pattern_slot: int = 0,
    brightness: int = 4,
    speed: int = 2,
) -> bytearray:
    """SET_LEDPARAM mode 13 (gen2 wire speed 4 - ui_speed)."""
    buf = bytearray(REPORT_LEN)
    buf[0] = 0
    buf[1] = SET_LEDPARAM
    buf[2] = PER_KEY_MODE
    buf[3] = max(0, min(4, 4 - speed))
    buf[4] = min(4, max(0, brightness))
    buf[5] = (pattern_slot & 0x0F) << 4
    buf[6] = 0
    buf[7] = 200
    buf[8] = 200
    _bit8(buf, 1, 9, 9)
    return buf


def build_get_ledparam_request() -> bytearray:
    buf = bytearray(REPORT_LEN)
    buf[0] = 0
    buf[1] = GET_LEDPARAM
    _bit7(buf, 1, 8, 8)
    return buf


def parse_led_mode_gen2(reply: bytes | bytearray) -> int | None:
    """Return backlight mode byte, or None if reply is not GET_LEDPARAM."""
    if len(reply) < 3:
        return None
    if reply[0] == GET_LEDPARAM:
        return int(reply[1])
    if reply[0] == 0 and reply[1] == GET_LEDPARAM:
        return int(reply[2])
    return None


def read_per_key_mode_windows(
    handle: int,
    *,
    set_feature: Callable[[int, bytearray], bool],
    get_feature: Callable[[int, bytearray], bool],
) -> int | None:
    req = build_get_ledparam_request()
    reply = bytearray(REPORT_LEN)
    if not set_feature(handle, req):
        return None
    if not get_feature(handle, reply):
        return None
    return parse_led_mode_gen2(reply)


def needs_per_key_mode_activation(mode: int | None) -> bool:
    return mode is None or mode != PER_KEY_MODE


def write_per_key_gen2(
    send: Callable[[bytearray], bool],
    colors: bytes | bytearray,
    *,
    pattern_slot: int = 0,
    activate: bool = True,
    pace: FlashPace | None = None,
    on_phase: Callable[[str, float], None] | None = None,
) -> UploadTiming:
    if len(colors) < GEN2_RGB_BYTES:
        raise ValueError(f"need at least {GEN2_RGB_BYTES} color bytes, got {len(colors)}")
    pace = pace or FlashPace()
    t0 = time.perf_counter()
    packets = gen2_userpic_packets(pattern_slot, colors)
    for pkt in packets:
        if not send(pkt):
            raise OSError("SetFeature failed during USERPIC upload")
        time.sleep(pace.page_gap_s)
    pages_s = time.perf_counter() - t0
    if on_phase:
        on_phase("pages", pages_s)

    settle_t0 = time.perf_counter()
    time.sleep(pace.settle_s)
    settle_s = time.perf_counter() - settle_t0
    if on_phase:
        on_phase("settle", settle_s)

    mode_s = 0.0
    mode_sent = False
    if activate:
        mode_t0 = time.perf_counter()
        pkt = set_led_per_key_mode_packet(pattern_slot=pattern_slot)
        if not send(pkt):
            raise OSError("SetFeature failed for LED mode 13")
        mode_s = time.perf_counter() - mode_t0
        mode_sent = True
        if on_phase:
            on_phase("mode", mode_s)

    total_s = time.perf_counter() - t0
    return UploadTiming(
        pages_s=pages_s,
        settle_s=settle_s,
        mode_s=mode_s,
        total_s=total_s,
        page_count=len(packets),
        mode_sent=mode_sent,
    )


def write_per_key_windows(
    handle: int,
    colors: bytes | bytearray,
    *,
    set_feature: Callable[[int, bytearray], bool],
    pattern_slot: int = 0,
    activate: bool = True,
    pace: FlashPace | None = None,
    on_phase: Callable[[str, float], None] | None = None,
) -> UploadTiming:
    if sys.platform != "win32":
        raise RuntimeError("Windows only")

    def send(pkt: bytearray) -> bool:
        return bool(set_feature(handle, pkt))

    return write_per_key_gen2(
        send,
        colors,
        pattern_slot=pattern_slot,
        activate=activate,
        pace=pace,
        on_phase=on_phase,
    )


def format_upload_timing(t: UploadTiming) -> str:
    return (
        f"pages={t.pages_s:.3f}s ({t.page_count} pkts)  "
        f"settle={t.settle_s:.3f}s  mode={t.mode_s:.3f}s  total={t.total_s:.3f}s"
    )