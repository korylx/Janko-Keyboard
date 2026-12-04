"""RY5088 / RongYuan-style HID depth stream (HallJoy rongyuan_stream_protocol).

Input reports: 32 bytes, report ID 5, command 0x1b in byte 1, slot in byte 4,
raw ADC in bytes 2-3 (little-endian). Control path still uses 65-byte feature
reports on vendor usage ffff:0002; stream uses a paired ffff:0001 input collection.

Board 3123 (R85 HE) is feature-poll only in HallJoy admission; this module still
attempts stream when configured — hardware may expose the interface even when
HallJoy uses attackshark_pro diagnostic poll.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

STREAM_REPORT_LEN = 32
VENDOR_USAGE_STREAM_INPUT = 1


def rongyuan_feature_request(
    cmd: int,
    a: int = 0,
    b: int = 0,
    page: int = 0,
    report_len: int = 65,
) -> bytearray:
    """65-byte vendor feature request (halljoy::rongyuan::Request)."""
    r = bytearray(report_len)
    r[1] = cmd & 0xFF
    r[2] = a & 0xFF
    r[3] = b & 0xFF
    r[4] = page & 0xFF
    total = sum(r[1:8]) & 0xFF
    r[8] = (255 - total) & 0xFF
    return r


def stream_enable_request(report_len: int = 65) -> bytearray:
    return rongyuan_feature_request(0x1B, 1, 0, 0, report_len)


def stream_disable_request(report_len: int = 65) -> bytearray:
    return rongyuan_feature_request(0x1B, 0, 0, 0, report_len)


def parse_stream_sample(data: bytes | bytearray) -> tuple[int, int] | None:
    """Return (slot, raw) or None. Matches halljoy::ry_stream::Parse."""
    if len(data) != STREAM_REPORT_LEN:
        return None
    if data[0] != 5 or data[1] != 0x1B or data[4] >= 128:
        return None
    raw = int(data[2]) | (int(data[3]) << 8)
    return int(data[4]), raw


def is_stream_input_descriptor(
    *,
    usage_page: int,
    usage: int,
    in_len: int,
    receiver: bool,
) -> bool:
    if receiver:
        return False
    if usage_page != 0xFFFF or usage != VENDOR_USAGE_STREAM_INPUT:
        return False
    # Caps often report InputReportByteLength 0; stream still uses 32-byte RID 5 reports.
    return in_len in (0, 32)


def is_stream_control_descriptor(
    *,
    usage_page: int,
    usage: int,
    feature_len: int,
    receiver: bool,
) -> bool:
    if receiver:
        return False
    if usage != 2:
        return False
    if usage_page not in (0xFFFF, 0xFF00):
        return False
    # Same as feature poll: FeatureReportByteLength is often 0 or 1 in caps; reports are 65 bytes.
    return True


@dataclass(frozen=True)
class StreamPair:
    control_path: str
    input_path: str


def find_stream_pair(rows: list[dict[str, Any]], vid: int, pid: int) -> StreamPair | None:
    """Pair vendor control + stream input collections for one keyboard."""
    controls: list[str] = []
    inputs: list[str] = []
    for r in rows:
        if int(r.get("vid") or 0) != vid or int(r.get("pid") or 0) != pid:
            continue
        path = r.get("path")
        if not path:
            continue
        up = int(r.get("usage_page") or 0)
        u = int(r.get("usage") or 0)
        if is_stream_control_descriptor(
            usage_page=up,
            usage=u,
            feature_len=int(r.get("feature_len") or 0),
            receiver=bool(r.get("receiver")),
        ):
            controls.append(str(path))
        if is_stream_input_descriptor(
            usage_page=up,
            usage=u,
            in_len=int(r.get("in_len") or 0),
            receiver=bool(r.get("receiver")),
        ):
            inputs.append(str(path))
    if len(controls) == 1 and len(inputs) == 1:
        return StreamPair(controls[0], inputs[0])
    if len(controls) == 1 and inputs:
        return StreamPair(controls[0], inputs[0])
    if controls and len(inputs) == 1:
        return StreamPair(controls[0], inputs[0])
    return None
