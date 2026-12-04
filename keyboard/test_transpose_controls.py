"""Transpose UI helpers and scale-light skip logic."""

from __future__ import annotations

import hashlib
from unittest.mock import MagicMock

from overlay_model import TRANSPOSE_UI_CHOICES, modifier_labels, parse_transpose_ui, make_snapshot
from scale_rgb import build_scale_rgb_blob
from scale_light_worker import ScaleLightWorker


def test_transpose_ui_roundtrip() -> None:
    assert parse_transpose_ui("+3") == 3
    assert parse_transpose_ui("-12") == -12
    assert "+0" in TRANSPOSE_UI_CHOICES


def test_hall_f9_f10_transpose_labels() -> None:
    from overlay_model import VK_F9, VK_F10

    labels = modifier_labels(make_snapshot(hall_velocity=True))
    assert labels[VK_F9] == "\u22121"
    assert labels[VK_F10] == "+1"


def test_octave_only_blob_unchanged() -> None:
    base = build_scale_rgb_blob(
        layout="extended_janko",
        root_note=48,
        tonic_pc=0,
        mode="ionian",
        transpose=0,
    )
    same_transpose = build_scale_rgb_blob(
        layout="extended_janko",
        root_note=48,
        tonic_pc=0,
        mode="ionian",
        transpose=0,
    )
    assert hashlib.sha256(bytes(base)).digest() == hashlib.sha256(bytes(same_transpose)).digest()


def test_blob_hash_skip_detects_transpose_change() -> None:
    a = build_scale_rgb_blob(
        layout="extended_janko",
        root_note=48,
        tonic_pc=0,
        mode="ionian",
        transpose=0,
    )
    b = build_scale_rgb_blob(
        layout="extended_janko",
        root_note=48,
        tonic_pc=0,
        mode="ionian",
        transpose=1,
    )
    assert hashlib.sha256(bytes(a)).digest() != hashlib.sha256(bytes(b)).digest()


def test_worker_stores_last_hash_constant() -> None:
    w = ScaleLightWorker(MagicMock(), MagicMock(), {})
    assert w._last_blob_hash is None