"""Windows smoke path for the Linear QWERTY MIDI loopback.

Run from the keyboard folder with Windows Python after building the native DLL:

    native\\lq_midi\\build.bat
    py -3 midi_smoke.py

This opens the app port, sends a short note on/off, then closes the sender.
The Windows loopback stays in place after close.
Ableton MPE verification is manual: enable Track, Remote, and MPE on
'Linear QWERTY MIDI'.
"""

from __future__ import annotations

import sys
import time

from midi_out import VIRTUAL_PORT_NAME, MidiOut, probe_windows_midi_services


def main() -> int:
    if sys.platform != "win32":
        print("midi_smoke.py requires Windows Python.", file=sys.stderr)
        return 1
    probe_windows_midi_services()
    midi = MidiOut(VIRTUAL_PORT_NAME, channel=0)
    try:
        print(f"Opened {midi.port_name!r}")
        midi.note_on(60, 96)
        time.sleep(0.05)
        midi.note_off(60)
        midi.control_change(64, 127)
        midi.control_change(64, 0)
        midi.pitch_bend(8192)
        print("Sent note, sustain, and centered pitch bend.")
    finally:
        midi.close()
    print("Closed the sender. Linear QWERTY MIDI stays available.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
