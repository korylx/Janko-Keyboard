"""MPE chord-to-chord legato pitch-bend slide engine."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable


def semitones_to_pb(semitones: float, pb_range: float = 48.0) -> int:
    """Convert signed semitone offset to 14-bit MIDI pitch bend (0..16383)."""
    if pb_range <= 0:
        return 8192
    raw = round((float(semitones) * 8192.0 / float(pb_range)) + 8192.0)
    return max(0, min(16383, int(raw)))


def he_slide_progress(raw: int, bottom_threshold: int, top_threshold: int) -> float:
    """Map HE raw ADC to slide progress ``0.0`` (bottom) -> ``1.0`` (released)."""
    top = max(0, int(top_threshold))
    bot = max(top + 1, int(bottom_threshold))
    r = int(raw)
    if r >= bot:
        return 0.0
    if r <= top:
        return 1.0
    return max(0.0, min(1.0, (bot - r) / float(bot - top)))


def he_bottom_threshold(scale_max: int, top_threshold: int) -> int:
    """Return full-press threshold with ~5% bottom plateau (min 20 raw units)."""
    scale = max(1, int(scale_max))
    margin = max(20, int(round(scale * 0.05)))
    return max(int(top_threshold) + 1, scale - margin)


def smooth_slide_progress(
    current: float, target: float, dt_s: float, tau_ms: float
) -> float:
    """Exponential low-pass filter on slide progress ``0.0..1.0``."""
    tgt = max(0.0, min(1.0, float(target)))
    cur = max(0.0, min(1.0, float(current)))
    if tau_ms <= 0.0 or dt_s <= 0.0:
        return tgt
    alpha = 1.0 - math.exp(-float(dt_s) / (float(tau_ms) / 1000.0))
    nxt = cur + alpha * (tgt - cur)
    if tgt >= 1.0 and nxt >= 0.998:
        return 1.0
    if tgt <= 0.0 and nxt <= 0.002:
        return 0.0
    return max(0.0, min(1.0, nxt))


@dataclass(frozen=True)
class OriginVoice:
    key: tuple[int, int]
    note: int
    channel: int
    current_bend_st: float = 0.0

    @property
    def effective_note(self) -> float:
        return float(self.note) + float(self.current_bend_st)


@dataclass
class TargetKey:
    key: tuple[int, int]
    note: int
    velocity: int
    held: bool = True


@dataclass
class SlideVoice:
    origin_key: tuple[int, int] | None
    target_key: tuple[int, int]
    sounding_note: int
    channel: int
    start_bend_st: float
    end_bend_st: float
    is_branch: bool = False
    alloc_key: tuple[int, int] = (0, 0)
    released: bool = False
    last_pb: int = 8192

    def bend_at(self, t: float) -> float:
        return self.start_bend_st + (self.end_bend_st - self.start_bend_st) * t


def build_slide_voices(
    origin: list[OriginVoice],
    targets: list[TargetKey],
    alloc_branch_channel: Callable[[tuple[int, int], int], tuple[int, tuple[int, int]]],
) -> list[SlideVoice]:
    """Map sorted origin voices to sorted target keys with branching/converging.

    - Equal counts (m == n): 1-to-1 origin[i] -> target[i]
    - Branching (n > m): origin[m-1] stays legato -> target[m-1]; extra target[m..]
      spawn pre-bent voices sounding target[i].note bent back to origin[m-1].note
    - Converging (m > n): extra origin[n..] bend toward target[n-1].note
    """
    if not origin or not targets:
        return []
    orig_sorted = sorted(origin, key=lambda v: (v.effective_note, v.key))
    targ_sorted = sorted(targets, key=lambda v: (v.note, v.key))
    m = len(orig_sorted)
    n = len(targ_sorted)
    voices: list[SlideVoice] = []

    common = min(m, n)
    for i in range(common):
        o = orig_sorted[i]
        t = targ_sorted[i]
        voices.append(
            SlideVoice(
                origin_key=o.key,
                target_key=t.key,
                sounding_note=o.note,
                channel=o.channel,
                start_bend_st=float(o.current_bend_st),
                end_bend_st=float(t.note - o.note),
                is_branch=False,
                alloc_key=o.key,
            )
        )

    if n > m:
        top_o = orig_sorted[m - 1]
        for i in range(m, n):
            t = targ_sorted[i]
            ch, alloc_key = alloc_branch_channel(t.key, i)
            voices.append(
                SlideVoice(
                    origin_key=None,
                    target_key=t.key,
                    sounding_note=t.note,
                    channel=ch,
                    start_bend_st=float(top_o.effective_note - t.note),
                    end_bend_st=0.0,
                    is_branch=True,
                    alloc_key=alloc_key,
                )
            )
    elif m > n:
        top_t = targ_sorted[n - 1]
        for i in range(n, m):
            o = orig_sorted[i]
            voices.append(
                SlideVoice(
                    origin_key=o.key,
                    target_key=top_t.key,
                    sounding_note=o.note,
                    channel=o.channel,
                    start_bend_st=float(o.current_bend_st),
                    end_bend_st=float(top_t.note - o.note),
                    is_branch=False,
                    alloc_key=o.key,
                )
            )

    return voices


@dataclass
class MpeChordSlideSession:
    """Tracks an active chord-to-chord MPE pitch-bend transition."""

    origin: list[OriginVoice] = field(default_factory=list)
    targets: dict[tuple[int, int], TargetKey] = field(default_factory=dict)
    voices: list[SlideVoice] = field(default_factory=list)
    started: bool = False
    timed_active: bool = False
    timed_t0: float = 0.0
    timed_duration_s: float = 0.3
    progress: float = 0.0
    last_he_poll_s: float = 0.0


@dataclass
class WaitingGlideVoice:
    """An unpressed MPE voice held open while Legato Glide is active."""

    alloc_key: tuple[int, int]
    sounding_note: int
    channel: int
    bend_st: float = 0.0

    @property
    def effective_note(self) -> float:
        return float(self.sounding_note) + float(self.bend_st)


@dataclass
class PendingGlideBranch:
    """A new key press waiting through the legato overlap grace window before branching."""

    key: tuple[int, int]
    note: int
    vel: int
    deadline: float


@dataclass
class ActiveGlide:
    """An in-flight timed MPE pitch-bend glide toward a target key."""

    target_key: tuple[int, int]
    alloc_key: tuple[int, int]
    sounding_note: int
    channel: int
    start_bend_st: float
    end_bend_st: float
    t0: float
    duration_s: float
    last_pb: int = 8192
    is_converged: bool = False
    released_early: bool = False

    def bend_at(self, now: float) -> tuple[float, float]:
        """Return (progress 0..1, bend_st) at timestamp `now`."""
        if self.duration_s <= 0.0:
            return 1.0, self.end_bend_st
        t = (now - self.t0) / self.duration_s
        if t <= 0.0:
            return 0.0, self.start_bend_st
        if t >= 1.0:
            return 1.0, self.end_bend_st
        return t, self.start_bend_st + t * (self.end_bend_st - self.start_bend_st)


def pick_closest_waiting_voice(
    waiting: list[WaitingGlideVoice], target_note: int
) -> int | None:
    """Return index of waiting voice closest in effective pitch to `target_note`."""
    if not waiting:
        return None
    best_idx = 0
    best_dist = abs(waiting[0].effective_note - target_note)
    for i in range(1, len(waiting)):
        d = abs(waiting[i].effective_note - target_note)
        if d < best_dist:
            best_dist = d
            best_idx = i
    return best_idx


def highest_sounding_pitch(entries: list[float]) -> float | None:
    """Return the highest effective pitch from `entries`, or None if empty."""
    if not entries:
        return None
    return max(entries)

    last_he_poll_s: float = 0.0
