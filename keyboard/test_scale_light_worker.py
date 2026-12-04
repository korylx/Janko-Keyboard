"""Scale light worker debounce / coalesce (no hardware)."""

from __future__ import annotations

from unittest.mock import MagicMock

from scale_light_worker import (
    DEFAULT_DEBOUNCE_MS,
    DEFAULT_FLASH_COOLDOWN_MS,
    ScaleLightWorker,
)

DEBOUNCE_S = DEFAULT_DEBOUNCE_MS / 1000.0
COOLDOWN_S = DEFAULT_FLASH_COOLDOWN_MS / 1000.0


def _worker() -> ScaleLightWorker:
    return ScaleLightWorker(MagicMock(), MagicMock(), {})


def test_debounce_blocks_until_quiet_period() -> None:
    w = _worker()
    w._pending = True
    w._last_request = 100.0
    assert not w._ready_to_upload(100.0)
    assert not w._ready_to_upload(100.0 + DEBOUNCE_S - 0.01)
    assert w._ready_to_upload(100.0 + DEBOUNCE_S)


def test_flash_cooldown_blocks_before_next_batch() -> None:
    w = _worker()
    w._pending = True
    w._last_request = 0.0
    w._flash_allowed_at = 200.0
    assert not w._ready_to_upload(199.0)
    assert w._ready_to_upload(200.0)


def test_no_upload_while_uploading() -> None:
    w = _worker()
    w._pending = True
    w._uploading = True
    w._last_request = 0.0
    assert not w._ready_to_upload(100.0)


def test_next_wake_is_latest_of_debounce_and_cooldown() -> None:
    w = _worker()
    w._pending = True
    w._last_request = 10.0
    w._flash_allowed_at = 20.0
    assert w._next_wake_at(0.0) == max(10.0 + DEBOUNCE_S, 20.0)


def test_wait_status_shows_cooldown() -> None:
    w = _worker()
    w._flash_allowed_at = 100.0
    msg = w._wait_status(95.0)
    assert "cooldown" in msg
    assert "5.0" in msg