"""Analytic poll schedule + strike-window sampling (no HID hardware)."""

from __future__ import annotations

from attackshark_analog import FN_PAGE_3123, poll_page_index


def page_for_slot(slot: int) -> int:
    return slot // 32


def pages_touched_over_cycles(
    start_cycle: int,
    count: int,
    *,
    fn_page: int = FN_PAGE_3123,
) -> dict[int, int]:
    """How many times each page index is requested over `count` poll cycles."""
    hits: dict[int, int] = {}
    for c in range(start_cycle, start_cycle + count):
        p = poll_page_index(c, fn_page)
        hits[p] = hits.get(p, 0) + 1
    return hits


def slot_refresh_interval_cycles(
    slot: int,
    *,
    fn_page: int = FN_PAGE_3123,
    window: int = 512,
) -> float:
    """Mean poll cycles between refreshes of `slot`'s page (analytic over `window`)."""
    page = page_for_slot(slot)
    hits = pages_touched_over_cycles(1, window, fn_page=fn_page)
    n = hits.get(page, 0)
    if n <= 0:
        return float(window)
    return window / n


def estimate_exchange_ms(exchange_delay_ms: float, *, page_changed: bool) -> float:
    """Time for one reader loop iteration (SetFeature+GetFeature sleeps)."""
    d = max(0, float(exchange_delay_ms))
    per_exchange = 2.0 * d
    exchanges = 2 if page_changed else 1
    return exchanges * per_exchange


def mean_cycle_ms(exchange_delay_ms: float, *, fn_page: int = FN_PAGE_3123) -> float:
    """Average ms per poll cycle including occasional page-change discard exchange."""
    prev: int | None = None
    total = 0.0
    n = 64
    for c in range(1, n + 1):
        page = poll_page_index(c, fn_page)
        changed = prev is not None and page != prev
        total += estimate_exchange_ms(exchange_delay_ms, page_changed=changed)
        prev = page
    return total / n


def slot_refresh_hz(
    slot: int,
    *,
    exchange_delay_ms: float = 1.0,
    poll_interval_ms: float = 0.0,
    fn_page: int = FN_PAGE_3123,
) -> float:
    cycle_s = (mean_cycle_ms(exchange_delay_ms) + max(0.0, poll_interval_ms)) / 1000.0
    if cycle_s <= 0:
        return 0.0
    cycles_per_s = 1.0 / cycle_s
    interval_cycles = slot_refresh_interval_cycles(slot, fn_page=fn_page)
    return cycles_per_s / interval_cycles


def simulate_stale_at_actuation(
    *,
    slot_refresh_hz: float,
    strike_window_ms: float,
    press_to_actuation_ms: float,
    rise_duration_ms: float,
    rise_start_ms: float | None = None,
    rest_raw: int = 0,
    peak_raw: int = 400,
    actuation_raw: int = 120,
) -> dict[str, float | int | bool]:
    """
    Discrete-time model: raw ramps linearly from rest to peak over rise_duration_ms
    after rise_start_ms; digital actuation fires at press_to_actuation_ms.
    Vendor samples arrive at slot_refresh_hz (fresh value each tick).
    """
    if slot_refresh_hz <= 0:
        return {
            "samples_in_window": 0,
            "raw_at_actuation": rest_raw,
            "raw_peak_in_window": rest_raw,
            "stale_zero_at_actuation": True,
            "delta_in_window": 0,
        }
    rise_start = (
        rise_start_ms / 1000.0
        if rise_start_ms is not None
        else (press_to_actuation_ms - rise_duration_ms) / 1000.0
    )
    dt_sample = 1.0 / slot_refresh_hz
    t_end = press_to_actuation_ms / 1000.0
    t_start = max(0.0, t_end - strike_window_ms / 1000.0)
    samples: list[tuple[float, int]] = []
    t = 0.0
    while t <= t_end + 1e-9:
        if t >= rise_start:
            t_rise = t - rise_start
            frac = min(1.0, t_rise / (rise_duration_ms / 1000.0)) if rise_duration_ms > 0 else 1.0
            raw = int(rest_raw + frac * (peak_raw - rest_raw))
        else:
            raw = rest_raw
        if t >= t_start - 1e-9:
            samples.append((t, raw))
        t += dt_sample
    in_window = [(t, r) for t, r in samples if t_start <= t <= t_end]
    raw_at = in_window[-1][1] if in_window else rest_raw
    raw_peak = max(r for _t, r in in_window) if in_window else rest_raw
    return {
        "samples_in_window": len(in_window),
        "raw_at_actuation": raw_at,
        "raw_peak_in_window": raw_peak,
        "stale_zero_at_actuation": raw_at <= rest_raw and raw_peak > actuation_raw,
        "delta_in_window": raw_peak - min(r for _t, r in in_window) if in_window else 0,
    }


def stroke_sample_history(
    *,
    slot_refresh_hz: float,
    press_to_actuation_ms: float,
    rise_duration_ms: float,
    rise_start_ms: float | None = None,
    rest_raw: int = 0,
    peak_raw: int = 400,
    actuation_raw: int = 120,
    t_margin_ms: float = 5.0,
) -> list[tuple[float, int]]:
    """Discrete (t, raw) samples for replay in strike estimator unit tests."""
    if slot_refresh_hz <= 0:
        return [(0.0, rest_raw)]
    rise_start = (
        rise_start_ms / 1000.0
        if rise_start_ms is not None
        else (press_to_actuation_ms - rise_duration_ms) / 1000.0
    )
    dt_sample = 1.0 / slot_refresh_hz
    t_end = press_to_actuation_ms / 1000.0
    t_start = max(0.0, rise_start - t_margin_ms / 1000.0)
    samples: list[tuple[float, int]] = []
    t = t_start
    while t <= t_end + 1e-9:
        if t >= rise_start:
            t_rise = t - rise_start
            frac = (
                min(1.0, t_rise / (rise_duration_ms / 1000.0))
                if rise_duration_ms > 0
                else 1.0
            )
            raw = int(rest_raw + frac * (peak_raw - rest_raw))
        else:
            raw = rest_raw
        samples.append((t, raw))
        t += dt_sample
    if not samples:
        samples.append((t_end, rest_raw))
    return samples
