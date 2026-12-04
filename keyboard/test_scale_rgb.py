"""Scale blob and gen2 USERPIC packet tests (no hardware)."""

from ry5088_light import (
    GEN2_RGB_BYTES,
    GET_LEDPARAM,
    PER_KEY_MODE,
    SET_USERPIC,
    build_get_ledparam_request,
    gen2_userpic_packet,
    gen2_userpic_packets,
    needs_per_key_mode_activation,
    parse_led_mode_gen2,
)
from scale_modes import pitch_classes_in_scale, parse_tonic
from scale_rgb import OVERLAY_TONIC, build_scale_rgb_blob, overlay_scale_fills


def test_d_major_pitch_classes() -> None:
    assert pitch_classes_in_scale(parse_tonic("D"), "ionian") == frozenset({2, 4, 6, 7, 9, 11, 1})


def test_userpic_header_and_checksum() -> None:
    chunk = bytes(56)
    pkt = gen2_userpic_packet(0, 0, chunk, is_last=False)
    assert pkt[0] == 0
    assert pkt[1] == SET_USERPIC
    assert pkt[3] == 0xFF
    assert (sum(pkt[1:8]) + pkt[8]) & 0xFF == 0xFF


def test_userpic_page_count() -> None:
    blob = bytes(GEN2_RGB_BYTES)
    pages = gen2_userpic_packets(0, blob)
    assert len(pages) == 7
    assert pages[-1][6] == 1


def test_d_major_blob_has_green_and_red() -> None:
    blob = build_scale_rgb_blob(
        layout="extended_janko",
        root_note=48,
        tonic_pc=2,
        mode="ionian",
    )
    greens = sum(1 for i in range(0, len(blob), 3) if blob[i + 1] > blob[i] and blob[i + 1] > blob[i + 2])
    reds = sum(1 for i in range(0, len(blob), 3) if blob[i] > blob[i + 1] and blob[i] > blob[i + 2])
    assert greens >= 10
    assert reds >= 10


def test_tonic_overlay_cyan() -> None:
    fills = overlay_scale_fills(
        layout="extended_janko",
        root_note=48,
        tonic_pc=2,
        mode="ionian",
    )
    assert OVERLAY_TONIC in fills.values()


def test_tonic_rgb_triple_in_blob() -> None:
    from scale_rgb import COLOR_TONIC

    blob = build_scale_rgb_blob(
        layout="extended_janko",
        root_note=48,
        tonic_pc=2,
        mode="ionian",
    )
    assert bytes(COLOR_TONIC) in bytes(blob)


def test_get_ledparam_request_windows_shape() -> None:
    req = build_get_ledparam_request()
    assert req[0] == 0
    assert req[1] == GET_LEDPARAM
    assert (sum(req[1:8]) + req[8]) & 0xFF == 0xFF


def test_parse_led_mode_windows_reply() -> None:
    reply = bytearray(65)
    reply[0] = 0
    reply[1] = GET_LEDPARAM
    reply[2] = PER_KEY_MODE
    assert parse_led_mode_gen2(reply) == PER_KEY_MODE


def test_needs_mode_activation() -> None:
    assert not needs_per_key_mode_activation(PER_KEY_MODE)
    assert needs_per_key_mode_activation(5)
    assert needs_per_key_mode_activation(None)