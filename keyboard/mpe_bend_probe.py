"""Standalone probe to test MPE per-note pitch bend (0xE0) in Surge XT.

Usage (from Windows Python in the keyboard folder):
    python mpe_bend_probe.py
    python mpe_bend_probe.py --port "Linear QWERTY MIDI" --range 48
    python mpe_bend_probe.py --rpn   # also send RPN 0 pitch-bend sensitivity
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from midi_out import MidiOut, canonical_port_name


def semitones_to_pb(semitones: float, pb_range: float = 48.0) -> int:
    """Convert a signed semitone offset to 14-bit MIDI pitch bend (0..16383)."""
    if pb_range <= 0:
        return 8192
    raw = round((semitones * 8192.0 / pb_range) + 8192.0)
    return max(0, min(16383, int(raw)))


def send_rpn_pb_range(midi: MidiOut, channel: int, semitones: int) -> None:
    """Send RPN 00 00 (Pitch Bend Sensitivity) on ``channel``."""
    midi.control_change(101, 0, channel)
    midi.control_change(100, 0, channel)
    midi.control_change(6, max(1, min(96, int(semitones))), channel)
    midi.control_change(38, 0, channel)


def load_default_port() -> str:
    cfg_path = Path(__file__).resolve().parent / "config.json"
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            port = str(data.get("port", "")).strip()
            if port:
                return canonical_port_name(port)
        except Exception:
            pass
    return canonical_port_name(None)


def run_probe(port: str, pb_range: float, send_rpn: bool) -> None:
    midi = MidiOut(port, channel=0, extra_channels=list(range(1, 16)))
    steps = 60
    try:
        if send_rpn:
            print(f"Sending RPN 0 Pitch Bend Sensitivity = +/-{int(pb_range)} st on ch 2..16...")
            for ch in range(1, 16):
                send_rpn_pb_range(midi, ch, int(round(pb_range)))
            time.sleep(0.05)

        # Test 1A: 1 note (G4) -> 3 notes (A4, C5, E5), keeping G4 legato for G4->A4
        print("\n[Test 1A] Branching (Legato G4->A4 + 2 new pre-bent C5, E5)")
        midi.pitch_bend(8192, 1)
        midi.note_on(67, 85, 1)  # G4
        time.sleep(0.8)

        midi.pitch_bend(semitones_to_pb(-5.0, pb_range), 2)
        midi.pitch_bend(semitones_to_pb(-9.0, pb_range), 3)
        midi.note_on(72, 85, 2)  # C5 starting at G4
        midi.note_on(76, 85, 3)  # E5 starting at G4

        for i in range(1, steps + 1):
            t = i / steps
            midi.pitch_bend(semitones_to_pb(2.0 * t, pb_range), 1)
            midi.pitch_bend(semitones_to_pb(-5.0 * (1.0 - t), pb_range), 2)
            midi.pitch_bend(semitones_to_pb(-9.0 * (1.0 - t), pb_range), 3)
            time.sleep(1.5 / steps)
        time.sleep(0.8)
        for note, ch in ((67, 1), (72, 2), (76, 3)):
            midi.note_off(note, channel=ch)
            midi.pitch_bend(8192, ch)
        time.sleep(0.6)

        # Test 1B: 1 note (G4) -> 3 notes (A4, C5, E5), cutting G4 and triggering 3 pre-bent note_ons
        print("\n[Test 1B] Branching (Cut G4 + 3 new pre-bent A4, C5, E5)")
        midi.pitch_bend(8192, 1)
        midi.note_on(67, 85, 1)  # G4
        time.sleep(0.8)

        midi.note_off(67, channel=1)
        midi.pitch_bend(semitones_to_pb(-2.0, pb_range), 2)
        midi.pitch_bend(semitones_to_pb(-5.0, pb_range), 3)
        midi.pitch_bend(semitones_to_pb(-9.0, pb_range), 4)
        midi.note_on(69, 85, 2)  # A4 starting at G4
        midi.note_on(72, 85, 3)  # C5 starting at G4
        midi.note_on(76, 85, 4)  # E5 starting at G4

        for i in range(1, steps + 1):
            t = i / steps
            midi.pitch_bend(semitones_to_pb(-2.0 * (1.0 - t), pb_range), 2)
            midi.pitch_bend(semitones_to_pb(-5.0 * (1.0 - t), pb_range), 3)
            midi.pitch_bend(semitones_to_pb(-9.0 * (1.0 - t), pb_range), 4)
            time.sleep(1.5 / steps)
        time.sleep(0.8)
        for note, ch in ((69, 2), (72, 3), (76, 4)):
            midi.note_off(note, channel=ch)
            midi.pitch_bend(8192, ch)
        time.sleep(0.6)

        # Test 2: 3 notes (A4, C5, E5) converging into 1 note (G4), then reversing back up
        print("\n[Test 2] Converging (A4, C5, E5 -> G4, then reversing back up)")
        for ch in (1, 2, 3):
            midi.pitch_bend(8192, ch)
        midi.note_on(69, 85, 1)  # A4
        midi.note_on(72, 85, 2)  # C5
        midi.note_on(76, 85, 3)  # E5
        time.sleep(0.8)

        for i in range(1, steps + 1):
            t = i / steps
            midi.pitch_bend(semitones_to_pb(-2.0 * t, pb_range), 1)
            midi.pitch_bend(semitones_to_pb(-5.0 * t, pb_range), 2)
            midi.pitch_bend(semitones_to_pb(-9.0 * t, pb_range), 3)
            time.sleep(1.5 / steps)
        time.sleep(0.7)

        print("  Reversing back up to (A4, C5, E5)...")
        for i in range(steps - 1, -1, -1):
            t = i / steps
            midi.pitch_bend(semitones_to_pb(-2.0 * t, pb_range), 1)
            midi.pitch_bend(semitones_to_pb(-5.0 * t, pb_range), 2)
            midi.pitch_bend(semitones_to_pb(-9.0 * t, pb_range), 3)
            time.sleep(1.2 / steps)
        time.sleep(0.6)

        for note, ch in ((69, 1), (72, 2), (76, 3)):
            midi.note_off(note, channel=ch)
            midi.pitch_bend(8192, ch)
        print("\nDone.")
    finally:
        midi.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Test MPE per-note pitch bend in Surge XT")
    parser.add_argument("--port", default=load_default_port(), help="MIDI output port name")
    parser.add_argument("--range", type=float, default=48.0, help="MPE pitch bend range in semitones (default 48)")
    parser.add_argument("--rpn", action="store_true", help="Send RPN 00 00 pitch bend sensitivity")
    args = parser.parse_args()
    if sys.platform != "win32":
        print("Run this probe from Windows Python (midi_out requires Windows MIDI Services).", file=sys.stderr)
        return 1
    from midi_out import canonical_port_name

    port = canonical_port_name(args.port)
    print(f"Opening MIDI port: {port!r} (MPE +/-{args.range} st)")
    run_probe(port, args.range, args.rpn)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
