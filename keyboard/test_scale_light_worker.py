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


def test_is_compatible_checks_reader_ready_and_handle() -> None:
    reader = MagicMock()
    reader.ready = True
    reader.vendor_hid_handle.return_value = 123
    w = ScaleLightWorker(reader, MagicMock(), {})
    assert w.is_compatible()

    reader.ready = False
    assert not w.is_compatible()

    reader.ready = True
    reader.vendor_hid_handle.return_value = None
    assert not w.is_compatible()

    assert not ScaleLightWorker(None, MagicMock(), {}).is_compatible()


def test_force_refresh_clears_last_blob_hash() -> None:
    w = _worker()
    w._last_blob_hash = b"abc"
    w.request_refresh(force=True)
    assert w._last_blob_hash is None
    assert w._pending


def test_gui_rgb_controls_do_not_trigger_keyboard_upload_until_button() -> None:
    from unittest.mock import patch

    proc = MagicMock()
    with (
        patch("hook.user32", MagicMock()),
        patch("hook.LowLevelKeyboardProc", proc),
        patch("hook.LowLevelMouseProc", proc),
    ):
        from hook import KeyboardController

        ctl = KeyboardController(
            MagicMock(),
            root_note=46,
            velocities={"default": 80},
            layout="extended_janko",
            hall_effect={"enabled": False},
        )
    assert not ctl.overlay_snapshot().keyboard_rgb_supported

    worker = MagicMock()
    worker.is_compatible.return_value = True
    ctl.bind_scale_light_worker(worker)
    assert ctl.overlay_snapshot().keyboard_rgb_supported

    # Auto-refresh is on by default (debounced, force=False)
    ctl.set_scale_light_enabled(True)
    ctl.set_scale_mode("dorian")
    ctl.set_scale_tonic_pc(2)
    ctl.set_transpose(2)
    assert worker.request_refresh.call_count == 4
    worker.request_refresh.assert_called_with(force=False)

    # Enabling manual RGB mode suppresses auto-refresh until Update KB RGB is clicked
    worker.request_refresh.reset_mock()
    ctl.set_manual_kb_rgb(True)
    assert ctl.overlay_snapshot().settings_manual_kb_rgb
    ctl.set_scale_mode("phrygian")
    ctl.set_scale_tonic_pc(4)
    ctl.set_transpose(1)
    worker.request_refresh.assert_not_called()

    ctl.upload_keyboard_rgb()
    worker.request_refresh.assert_called_once_with(force=True)