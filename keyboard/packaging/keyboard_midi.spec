# PyInstaller spec — run from keyboard/: packaging\build.bat
# pylint: disable=undefined-variable

import sys
from pathlib import Path

_spec = Path(SPEC).resolve()
_packaging = _spec.parent
_keyboard = _packaging.parent

sys.path.insert(0, str(_keyboard))
sys.path.insert(0, str(_packaging))

from pyinstaller_hiddenimports import HIDDEN_IMPORTS  # noqa: E402

block_cipher = None

_native = _keyboard / "native" / "lq_midi"
_native_binaries = []
for _name in ("lq_midi.dll", "Windows.Devices.Midi2.dll", "Windows.Devices.Midi2.pri"):
    _path = _native / _name
    if _path.is_file():
        _native_binaries.append((str(_path), "."))

a = Analysis(
    [str(_keyboard / "main.py")],
    pathex=[str(_keyboard)],
    binaries=_native_binaries,
    datas=[
        (str(_packaging / "ship" / "config.json"), "."),
        (str(_keyboard / "remap_presets"), "remap_presets"),
        (str(_keyboard / "docs" / "ableton_options_settings.png"), "docs"),
        (str(_keyboard / "docs" / "ableton_silt_midi.png"), "docs"),
        (str(_keyboard / "checkmark.svg"), "."),
        (str(_keyboard / "arrow_up.svg"), "."),
        (str(_keyboard / "arrow_down.svg"), "."),
        (str(_keyboard / "silt.ico"), "."),
    ],
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(_packaging / "runtime_hook_frozen.py")],
    excludes=[
        "test",
        "unittest",
        "pytest",
        "pip",
        "setuptools",
        "distutils",
        "email",
        "html",
        "http",
        "xmlrpc",
        "pydoc",
        "doctest",
        "tkinter",
        "_tkinter",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Silt",
    icon=str(_keyboard / "silt.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Silt",
)