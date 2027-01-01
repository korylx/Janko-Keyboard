"""Front door for keyboard tests: press keys, move Hall keys, read MIDI."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import hook_clock


class RecordingMidi:
    """MidiOut stand-in that records every call in order."""

    def __init__(self, channel: int = 0) -> None:
        self.channel = int(channel)
        self.channels = [self.channel]
        self.events: list[tuple] = []

    def note_on(self, note: int, velocity: int, channel: int | None = None) -> None:
        self.events.append(("note_on", int(note), int(velocity), self._ch(channel)))

    def note_off(self, note: int, velocity: int = 0, channel: int | None = None) -> None:
        self.events.append(("note_off", int(note), int(velocity), self._ch(channel)))

    def control_change(self, cc: int, value: int, channel: int | None = None) -> None:
        self.events.append(("cc", int(cc), int(value), self._ch(channel)))

    def poly_aftertouch(
        self, note: int, pressure: int, channel: int | None = None
    ) -> None:
        self.events.append(("poly_at", int(note), int(pressure), self._ch(channel)))

    def channel_aftertouch(self, pressure: int, channel: int | None = None) -> None:
        self.events.append(("ch_at", int(pressure), self._ch(channel)))

    def pitch_bend(self, value: int, channel: int | None = None) -> None:
        self.events.append(("bend", int(value), self._ch(channel)))

    def sustain(self, down: bool, channel: int | None = None) -> None:
        value = 127 if down else 0
        if channel is not None:
            self.control_change(64, value, channel)
            return
        for ch in list(self.channels):
            self.control_change(64, value, ch)

    def panic(self) -> None:
        self.events.append(("panic",))

    def close(self) -> None:
        self.events.append(("close",))

    def _ch(self, channel: int | None) -> int:
        return self.channel if channel is None else int(channel)

    def notes_on(self) -> list[tuple]:
        return [event for event in self.events if event[0] == "note_on"]

    def notes_off(self) -> list[tuple]:
        return [event for event in self.events if event[0] == "note_off"]

    def clear(self) -> None:
        self.events.clear()


class FakeHall:
    def __init__(self, rest_raw: int = 12, scale: int = 1000) -> None:
        self.ready = True
        self.rest_raw = int(rest_raw)
        self.scale = int(scale)
        self.raw_by_vk: dict[int, int] = {}
        self.vel_by_vk: dict[int, int] = {}
        self.pressed: dict[int, bool] = {}

    def travel_scale_max(self) -> int:
        return self.scale

    def read_travel_detail(self, vk: int) -> tuple[float, int, int]:
        raw = int(self.raw_by_vk.get(int(vk), self.rest_raw))
        return (min(1.0, raw / float(self.scale)), raw, int(vk) & 0x7F)

    def strike_features_for_vk(self, vk: int, _curve: Any) -> Any:
        from strike_estimators import StrikeFeatures

        vel = int(self.vel_by_vk.get(int(vk), 80))
        raw = int(self.raw_by_vk.get(int(vk), self.rest_raw))
        return StrikeFeatures(
            velocity=vel,
            delta_raw=float(vel),
            window_ms=10.0,
            speed_raw_per_ms=float(vel),
            raw_peak=raw,
            travel=min(1.0, raw / float(self.scale)),
            v_stroke=float(vel),
            v_peak=float(vel),
        )

    def set_key_pressed(self, vk: int, down: bool) -> None:
        self.pressed[int(vk)] = bool(down)

    def set_raw(self, vk: int, raw: int) -> None:
        self.raw_by_vk[int(vk)] = int(raw)


def _user32() -> MagicMock:
    user32 = MagicMock()
    user32.GetKeyState.return_value = 0
    user32.GetKeyboardState.return_value = 0
    user32.GetAsyncKeyState.return_value = 0
    return user32


class PlaySession:
    """One controller, driven only through the public front door."""

    def __init__(
        self,
        *,
        hall: bool = False,
        raw_note_on: bool = True,
        mpe: bool = True,
        dual_channel: bool = False,
        key_remaps: dict | None = None,
        layout: str = "extended_janko",
        root_note: int = 48,
        strum_auto_fret_grace_ms: int = 100,
        hall_enabled: bool | None = None,
        midi_channel: int = 0,
        controller_options: dict[str, Any] | None = None,
    ) -> None:
        hook_clock.reset()
        self._patches = (
            patch("hook.user32", _user32()),
            patch("hook.LowLevelKeyboardProc", MagicMock()),
            patch("hook.LowLevelMouseProc", MagicMock()),
        )
        for item in self._patches:
            item.start()
        from hook import KeyboardController

        self.midi = RecordingMidi(midi_channel)
        self.hall = FakeHall() if hall or hall_enabled else None
        enabled = hall if hall_enabled is None else bool(hall_enabled)
        hall_effect = {
            "enabled": enabled,
            "raw_note_on": bool(raw_note_on) if enabled else False,
            "rest_raw": 12,
            "release_raw": 20,
            "actuation_raw": 100,
            "release_confirm_ms": 0,
        }
        kwargs: dict[str, Any] = dict(
            root_note=root_note,
            velocities={"default": 80, "mode": "fixed"},
            layout=layout,
            mpe=mpe,
            dual_channel=dual_channel,
            hall_analog=self.hall,
            hall_effect=hall_effect,
            aftertouch={"enabled": False},
            scale_fun_keys=False,
            start_armed=True,
            strum_auto_fret_grace_ms=strum_auto_fret_grace_ms,
            chord_slide_ms=200,
            chord_slide_smooth_ms=0,
            legato_glide_grace_ms=100,
        )
        if key_remaps is not None:
            kwargs["key_remaps"] = key_remaps
        if controller_options is not None:
            kwargs.update(controller_options)
        kwargs["hall_analog"] = self.hall
        self.controller = KeyboardController(self.midi, **kwargs)
        self.controller.enabled = True

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> PlaySession:
        """Build a session using the same controller settings as app_runtime."""
        hall_effect = dict(config.get("hall_effect") or {})
        hall_enabled = bool(hall_effect.get("enabled", False))
        return cls(
            hall=hall_enabled,
            hall_enabled=hall_enabled,
            raw_note_on=bool(hall_effect.get("raw_note_on", True)),
            mpe=bool(config.get("mpe", False)),
            dual_channel=bool(config.get("dual_channel", False)),
            key_remaps=config.get("key_remaps"),
            layout=str(config.get("layout", "extended_janko")),
            root_note=int(config.get("root_note", 46)),
            midi_channel=int(config.get("channel", 0)),
            strum_auto_fret_grace_ms=int(config.get("strum_auto_fret_grace_ms", 100)),
            controller_options={
                "velocities": config.get("velocity", {}),
                "true_janko": bool(config.get("true_janko", False)),
                "channel_high_rows": int(config.get("channel_high_rows", 1)),
                "chord_slide_ms": int(config.get("chord_slide_ms", 300)),
                "chord_slide_smooth_ms": int(config.get("chord_slide_smooth_ms", 20)),
                "legato_glide_grace_ms": int(config.get("legato_glide_grace_ms", 100)),
                "legato_glide_finish_on_release": bool(
                    config.get("legato_glide_finish_on_release", True)
                ),
                "freeze_cc_grace_ms": int(config.get("freeze_cc_grace_ms", 30)),
                "freeze_cc_pickup_tolerance": int(
                    config.get("freeze_cc_pickup_tolerance", 5)
                ),
                "strum_fast_ms": int(config.get("strum_fast_ms", 10)),
                "strum_slow_ms": int(config.get("strum_slow_ms", 85)),
                "strum_silent_fret": bool(config.get("strum_silent_fret", False)),
                "mpe_pb_range": float(config.get("mpe_pb_range", 48.0)),
                "hall_effect": hall_effect,
                "aftertouch": config.get("aftertouch"),
                "scale_fun_keys": config.get("scale_fun_keys"),
                "space_pedal": config.get("space_pedal"),
                "arm_chord_vk": config.get("arm_chord_vk", "a"),
                "start_armed": bool(config.get("start_armed", True)),
                "bottom_rows_semitones": int(config.get("bottom_rows_semitones", 2)),
                "transpose": int(config.get("transpose", 0)),
            },
        )

    def close(self) -> None:
        for item in self._patches:
            item.stop()
        hook_clock.reset()

    def press(self, vk: int) -> None:
        self.controller.ingest_key(vk, False)

    def release(self, vk: int) -> None:
        self.controller.ingest_key(vk, True)

    def hall_raw(self, vk: int, raw: int) -> None:
        if self.hall is None:
            raise RuntimeError("Hall reader is not enabled")
        self.hall.set_raw(vk, raw)

    def poll_hall(self) -> None:
        self.controller.poll_hall()

    def advance(self, ms: float) -> None:
        self.controller.advance_ms(ms)

    def snapshot(self):
        return self.controller.overlay_snapshot()

    def events(self) -> list[tuple]:
        return list(self.midi.events)
