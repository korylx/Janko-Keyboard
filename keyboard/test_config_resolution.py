"""Tests for writable config.json resolution in portable vs read-only install dirs."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_runtime
from config_io import save_config


class ResolveConfigPathTests(unittest.TestCase):
    def test_dev_mode_uses_beside_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_path = base / "config.json"
            cfg_path.write_text('{"first_run_initialized": false}\n', encoding="utf-8")
            with (
                mock.patch.object(sys, "frozen", False, create=True),
                mock.patch.object(app_runtime, "app_base_dir", return_value=base),
            ):
                resolved = app_runtime.resolve_config_path()
                self.assertEqual(resolved, cfg_path)

    def test_frozen_writable_dir_keeps_beside_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_path = base / "config.json"
            cfg_path.write_text('{"first_run_initialized": false}\n', encoding="utf-8")
            with (
                mock.patch.object(sys, "frozen", True, create=True),
                mock.patch.object(app_runtime, "app_base_dir", return_value=base),
                mock.patch.object(app_runtime, "_dir_is_writable", return_value=True),
            ):
                resolved = app_runtime.resolve_config_path()
                self.assertEqual(resolved, cfg_path)

    def test_frozen_readonly_dir_seeds_user_config_and_persists_first_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            install_dir = Path(tmp) / "Program Files" / "Linear QWERTY MIDI"
            install_dir.mkdir(parents=True)
            shipped = install_dir / "config.json"
            shipped.write_text(
                json.dumps({"first_run_initialized": False, "port": "Linear QWERTY MIDI"})
                + "\n",
                encoding="utf-8",
            )
            local_appdata = Path(tmp) / "LocalAppData"
            with (
                mock.patch.object(sys, "frozen", True, create=True),
                mock.patch.object(app_runtime, "app_base_dir", return_value=install_dir),
                mock.patch.object(app_runtime, "_dir_is_writable", return_value=False),
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local_appdata)}),
            ):
                first = app_runtime.resolve_config_path()
                expected = local_appdata / "LinearQwertyMidi" / "config.json"
                self.assertEqual(first, expected)
                self.assertTrue(first.is_file())
                data = json.loads(first.read_text(encoding="utf-8"))
                self.assertFalse(data["first_run_initialized"])

                data["first_run_initialized"] = True
                save_config(first, data)

                # Shipped config stays untouched; subsequent launches read persisted flag.
                self.assertFalse(
                    json.loads(shipped.read_text(encoding="utf-8"))["first_run_initialized"]
                )
                second = app_runtime.resolve_config_path()
                self.assertEqual(second, expected)
                self.assertTrue(
                    json.loads(second.read_text(encoding="utf-8"))["first_run_initialized"]
                )

    def test_dir_is_writable_returns_false_quickly_for_program_files(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows-only Program Files check")
        import time

        target = Path(r"C:\Program Files\Linear QWERTY MIDI")
        if not target.is_dir():
            self.skipTest("App not installed in Program Files")
        t0 = time.monotonic()
        writable = app_runtime._dir_is_writable(target)
        elapsed = time.monotonic() - t0
        self.assertFalse(writable)
        self.assertLess(elapsed, 0.5)

    def test_frozen_readonly_dir_falls_back_to_bundled_when_beside_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            install_dir = Path(tmp) / "Program Files" / "Linear QWERTY MIDI"
            install_dir.mkdir(parents=True)
            bundled = Path(tmp) / "_internal" / "config.json"
            bundled.parent.mkdir(parents=True)
            bundled.write_text('{"first_run_initialized": false}\n', encoding="utf-8")
            local_appdata = Path(tmp) / "LocalAppData"
            with (
                mock.patch.object(sys, "frozen", True, create=True),
                mock.patch.object(app_runtime, "app_base_dir", return_value=install_dir),
                mock.patch.object(app_runtime, "_dir_is_writable", return_value=False),
                mock.patch.object(
                    app_runtime, "_bundled_config_candidates", return_value=[bundled]
                ),
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local_appdata)}),
            ):
                resolved = app_runtime.resolve_config_path()
                self.assertEqual(resolved, local_appdata / "LinearQwertyMidi" / "config.json")
                self.assertTrue(resolved.is_file())


if __name__ == "__main__":
    unittest.main()
