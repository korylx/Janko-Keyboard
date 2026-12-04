"""Hall-depth rate integrators for arrow-key CC pairs (testable without Win32)."""

from __future__ import annotations

from dataclasses import dataclass, field

from mouse_cc import cc_int
from travel_curve import TravelCurve

VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28

LR_PAIR = (VK_LEFT, VK_RIGHT)
UD_PAIR = (VK_UP, VK_DOWN)


def direction_for_vk(vk: int) -> int:
    """−1 toward 0 (left/down), +1 toward 127 (right/up)."""
    if vk in (VK_LEFT, VK_DOWN):
        return -1
    if vk in (VK_RIGHT, VK_UP):
        return 1
    return 0


@dataclass
class ArrowPair:
    """Two arrow keys; newer key-down wins when both are held."""

    vks: tuple[int, int]
    _down: dict[int, bool] = field(default_factory=dict)
    _seq: dict[int, int] = field(default_factory=dict)
    _next_seq: int = 0

    def key_down(self, vk: int) -> None:
        if vk not in self.vks:
            return
        self._next_seq += 1
        self._down[vk] = True
        self._seq[vk] = self._next_seq

    def key_up(self, vk: int) -> None:
        if vk not in self.vks:
            return
        self._down[vk] = False

    def winner_vk(self) -> int | None:
        best_vk: int | None = None
        best_seq = -1
        for vk in self.vks:
            if not self._down.get(vk):
                continue
            seq = self._seq.get(vk, 0)
            if seq > best_seq:
                best_seq = seq
                best_vk = vk
        return best_vk

    def clear(self) -> None:
        for vk in self.vks:
            self._down[vk] = False


@dataclass
class ArrowCcConfig:
    lr_cc: int = 14
    ud_cc: int = 15
    channel: int | None = None
    rate: float = 80.0
    initial_lr: float = 64.0
    initial_ud: float = 64.0
    raw_min: int = 0
    deadzone_raw: int = 0
    norm_deadzone: float = 0.0
    depth_exponent: float = 2.0
    depth_ratio: float = 10.0
    curve: TravelCurve = field(default_factory=TravelCurve)
    debug: bool = False

    @classmethod
    def from_dict(
        cls,
        block: dict | None,
        *,
        hall_rest_raw: int,
        vel_block: dict | None,
    ) -> ArrowCcConfig:
        cfg = dict(block or {})
        ch = cfg.get("channel")
        channel = None if ch in (None, "null") else int(ch)
        raw_min = cfg.get("raw_min")
        rest = hall_rest_raw if raw_min in (None, "null") else max(0, int(raw_min))
        dz_cfg = cfg.get("deadzone_raw")
        if dz_cfg in (None, "null"):
            deadzone_raw = max(0, hall_rest_raw + 6)
        else:
            deadzone_raw = max(0, int(dz_cfg))
        norm_dead = float(cfg.get("deadzone", 0.0))
        del vel_block  # arrow rate curve is arrow_cc-only (not hall velocity.curve)
        exp = float(cfg.get("depth_exponent", 2.0))
        if exp < 0.1:
            exp = 0.1
        ratio = float(cfg.get("depth_ratio", 10.0))
        if ratio < 1.0:
            ratio = 1.0
        curve = TravelCurve.from_dict({"deadzone": norm_dead, "curve": "linear"})
        return cls(
            lr_cc=int(cfg.get("lr_cc", 14)),
            ud_cc=int(cfg.get("ud_cc", 15)),
            channel=channel,
            rate=max(0.0, float(cfg.get("rate", 80.0))),
            initial_lr=float(cfg.get("initial_lr", 64.0)),
            initial_ud=float(cfg.get("initial_ud", 64.0)),
            raw_min=rest,
            deadzone_raw=deadzone_raw,
            norm_deadzone=norm_dead,
            depth_exponent=exp,
            depth_ratio=ratio,
            curve=curve,
            debug=bool(cfg.get("debug", False)),
        )


def stroke_relative_travel(
    raw: int,
    raw_start: int,
    stroke_peak: int,
    *,
    effective_floor: int,
    release_raw: int = 0,
    min_span_raw: int = 12,
) -> float:
    """0 at press onset, →1 as raw approaches this stroke's peak (within-press depth)."""
    r = int(raw)
    if r <= release_raw or r <= effective_floor:
        return 0.0
    start = int(raw_start)
    peak = max(int(stroke_peak), start)
    span = peak - start
    if span < max(1, int(min_span_raw)):
        return 0.0
    return max(0.0, min(1.0, (r - start) / float(span)))


def rate_from_depth(
    t_stroke: float,
    rate: float,
    *,
    exponent: float,
    depth_ratio: float,
    norm_deadzone: float = 0.0,
) -> float:
    """CC units/sec: ``rate/depth_ratio`` at stroke start → ``rate`` at full depth, shaped by t^exp."""
    if rate <= 0.0:
        return 0.0
    ratio = max(1.0, float(depth_ratio))
    lo = float(rate) / ratio
    hi = float(rate)
    t0 = max(0.0, min(1.0, float(t_stroke)))
    if t0 <= 0.0:
        return lo
    t = apply_norm_deadzone(t0, norm_deadzone)
    if t <= 0.0:
        return lo
    exp = max(0.1, float(exponent))
    return lo + (hi - lo) * (t**exp)


def linear_travel_fraction(
    raw: int,
    raw_min: int,
    deadzone_raw: int,
    stroke_peak: int,
    press_ceiling: int,
    scale_max: int,
    *,
    release_raw: int = 0,
) -> float:
    effective_floor = raw_min + deadzone_raw
    if raw <= release_raw or raw <= effective_floor:
        return 0.0
    raw_max = max(
        press_ceiling,
        stroke_peak,
        scale_max,
        effective_floor + 1,
    )
    return max(0.0, min(1.0, (int(raw) - effective_floor) / float(raw_max - effective_floor)))


def apply_norm_deadzone(t: float, deadzone: float) -> float:
    dz = max(0.0, min(0.5, float(deadzone)))
    if t <= dz:
        return 0.0
    span = 1.0 - dz
    if span <= 0:
        return 1.0
    return max(0.0, min(1.0, (t - dz) / span))


def depth_rate_factor(t_linear: float, *, exponent: float, depth_ratio: float) -> float:
    """Map linear travel to rate multiplier: shallow ~1/ratio, full depth → 1, shaped by t^exp."""
    t = max(0.0, min(1.0, float(t_linear)))
    exp = max(0.1, float(exponent))
    ratio = max(1.0, float(depth_ratio))
    curved = t**exp
    if ratio <= 1.0:
        return curved
    min_f = 1.0 / ratio
    return min_f + (1.0 - min_f) * curved


def travel_factor(
    raw: int,
    raw_min: int,
    deadzone_raw: int,
    stroke_peak: int,
    press_ceiling: int,
    scale_max: int,
    curve: TravelCurve,
    *,
    release_raw: int = 0,
    norm_deadzone: float = 0.0,
    depth_exponent: float = 2.0,
    depth_ratio: float = 10.0,
    raw_start: int | None = None,
) -> float:
    """Rate multiplier 0..1 (legacy path when raw_start is None uses board-scale travel)."""
    del curve, press_ceiling  # stroke-relative path ignores these
    effective_floor = raw_min + deadzone_raw
    if raw_start is not None:
        t_lin = stroke_relative_travel(
            raw,
            raw_start,
            stroke_peak,
            effective_floor=effective_floor,
            release_raw=release_raw,
        )
    else:
        t_lin = linear_travel_fraction(
            raw,
            raw_min,
            deadzone_raw,
            stroke_peak,
            press_ceiling,
            scale_max,
            release_raw=release_raw,
        )
    if t_lin <= 0.0:
        return 0.0
    t_lin = apply_norm_deadzone(t_lin, norm_deadzone)
    return depth_rate_factor(
        t_lin,
        exponent=depth_exponent,
        depth_ratio=depth_ratio,
    )


def arrow_rate_per_second(
    raw: int,
    stroke_peak: int,
    press_ceiling: int,
    cfg: ArrowCcConfig,
    *,
    release_raw: int = 0,
) -> tuple[float, float, int]:
    """Rate from hall raw using the same span as ``del_cc`` / ``_poll_hall_cc``."""
    from travel_curve import cc127_from_raw_range

    effective_floor = cfg.raw_min + cfg.deadzone_raw
    if raw <= release_raw or raw <= effective_floor:
        return 0.0, 0.0, effective_floor + 1
    raw_max = max(int(press_ceiling), int(stroke_peak), effective_floor + 1)
    t = cc127_from_raw_range(
        raw,
        cfg.raw_min,
        raw_max,
        cfg.curve,
        deadzone_raw=cfg.deadzone_raw,
    ) / 127.0
    rate = rate_from_depth(
        t,
        cfg.rate,
        exponent=cfg.depth_exponent,
        depth_ratio=cfg.depth_ratio,
        norm_deadzone=0.0,
    )
    return rate, t, raw_max


def integrate_cc(
    value: float,
    direction: int,
    travel: float,
    rate: float,
    dt_sec: float,
) -> float:
    """Move CC level by rate * travel * dt in direction; clamp 0..127."""
    if direction == 0 or rate <= 0 or dt_sec <= 0 or travel <= 0:
        return max(0.0, min(127.0, float(value)))
    delta = direction * travel * rate * dt_sec
    return max(0.0, min(127.0, float(value) + delta))


def cc_value_changed(sent: int, value: float) -> tuple[int, bool]:
    """Return rounded CC and whether it differs from last sent."""
    mapped = cc_int(value)
    return mapped, mapped != sent
