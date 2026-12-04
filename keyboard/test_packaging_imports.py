"""Import every module required at runtime (CI on Linux; catches missing PyInstaller hiddenimports)."""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "packaging"))
from pyinstaller_hiddenimports import APP_MODULES, TK_MODULES

# ctypes WINFUNCTYPE / WinDLL — import only on Windows (Linux CI still checks the rest).
_WIN32_ONLY_MODULES = frozenset(
    {
        "app_runtime",
        "hook",
        "midi_out",
        "raw_mouse",
        "attackshark_analog",
        "overlay_ui",
    }
)


class PackagingImportTests(unittest.TestCase):
    def test_app_modules_import(self) -> None:
        failures: list[str] = []
        for name in APP_MODULES:
            if sys.platform != "win32" and name in _WIN32_ONLY_MODULES:
                continue
            try:
                importlib.import_module(name)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{name}: {exc}")
        if failures:
            self.fail("Import errors:\n" + "\n".join(failures))

    def test_win32_modules_listed(self) -> None:
        self.assertTrue(_WIN32_ONLY_MODULES <= frozenset(APP_MODULES))

    def test_tk_modules_exist_on_windows_only(self) -> None:
        if sys.platform != "win32":
            self.skipTest("tkinter not required on non-Windows CI")
        for name in TK_MODULES:
            importlib.import_module(name)


if __name__ == "__main__":
    unittest.main()