"""Extracted KeyboardController methods."""

from __future__ import annotations

import threading
import time
from typing import Any

import hook_clock
from aftertouch_channel import AftertouchStroke, last_held_key_in_order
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
from hook_modifiers import (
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
    LLKHF_UP,
    _MODIFIER_LR,
    canonical_modifier_vk,
    modifier_event_vks,
)
from key_remaps import KeyRemap, default_key_remaps, is_protected_vk, key_remaps_to_config, parse_key_remap
from key_remaps import key_remap_to_dict, parse_key_remaps_config
from keymap import apply_bottom_rows_offset, offsets_for, parse_arm_chord_vk
from scale_fun_keys import COLUMN_NUMBER_VKS, COLUMN_Q_VKS
from velocity_sample import VelocityModel, clamp_velocity
from travel_curve import TravelCurve
from keymap import (
    HIGH_ROW_VKS,
    LOW_ROW_VKS,
    lower_octave_shift_vks_for,
    resolve_mapped_midi_note,
    upper_octave_shift_vks_for,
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
from mouse_cc import PITCH_CENTER, PITCH_MAX
from overlay_model import OverlaySnapshot
from scale_fun_keys import scale_fun_degree_index, scale_fun_midi_at_index
from strike_estimators import StrikeFeatures
from strum import (
    StrumSession,
    StrumStep,
    build_strum_schedule,
    sort_strum_targets,
    strum_step_ms_from_velocity,
)
from travel_curve import cc127_from_raw_range, pitch_bend_from_raw_range

VK_F6 = 0x75
VK_FN = 1033
VK_OEM_3 = 0xC0
VK_OEM_5 = 0xDC
_OVERLAY_HALL_VKS = frozenset({VK_SPACE})


class ExpressionMixin:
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
                if not self._step_active_glides(hook_clock.monotonic()):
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
        now = hook_clock.monotonic()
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
        now = hook_clock.monotonic()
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
            now = hook_clock.monotonic()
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
        now = hook_clock.monotonic()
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
        now = hook_clock.monotonic()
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
                elapsed = hook_clock.monotonic() - sess.timed_t0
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
            sess.timed_t0 = hook_clock.monotonic()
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
                now = hook_clock.monotonic()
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
            now_slide = hook_clock.monotonic()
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

    def _trigger_freeze_cc(self) -> None:
        active = [
            b
            for b in self._hall_cc_bindings
            if b.is_remap_cc and b.mode == "continuous" and b.down
        ]
        if active:
            now = hook_clock.monotonic()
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
            or hook_clock.monotonic() < self._strum_auto_fret_until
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
                hook_clock.monotonic() + self._strum_auto_fret_grace_ms / 1000.0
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
                if not self._step_strum_session(hook_clock.monotonic()):
                    self._strum_timer_running = False
                    break

    def _trigger_strum(
        self,
        *,
        high_to_low: bool,
        vel: int,
        now: float | None = None,
    ) -> None:
        cur = hook_clock.monotonic() if now is None else now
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
                    if not self._strum_fret_toggled:
                        self._strum_auto_fret_until = 0.0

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

