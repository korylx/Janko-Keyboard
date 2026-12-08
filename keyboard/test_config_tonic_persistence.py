from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from config_io import save_config, set_scale_light_config
from scale_light_worker import parse_scale_light_config
from scale_modes import tonic_ui_choices
from overlay_model import make_snapshot


class ConfigTonicPersistenceTests(unittest.TestCase):
    def test_tonic_choices_support_flat_spelling_and_snapshot_default(self) -> None:
        self.assertEqual(tonic_ui_choices(True)[1:4], ("Db", "D", "Eb"))
        self.assertEqual(tonic_ui_choices()[1:4], ("C#", "D", "D#"))
        self.assertFalse(make_snapshot().settings_sharps_as_flats)
        self.assertTrue(make_snapshot(settings_sharps_as_flats=True).settings_sharps_as_flats)

    def test_selected_tonic_survives_config_save_and_reload(self) -> None:
        cfg = {"scale_light": {"enabled": True, "mode": "ionian", "tonic": "C"}}

        set_scale_light_config(cfg, enabled=True, mode="ionian", tonic_pc=9)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            save_config(path, cfg)
            loaded = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(loaded["scale_light"]["tonic"], "A")
        self.assertEqual(parse_scale_light_config(loaded["scale_light"])["tonic_pc"], 9)

    def test_tonic_write_repairs_invalid_scale_light_block(self) -> None:
        cfg = {"scale_light": None}

        set_scale_light_config(cfg, enabled=False, mode="aeolian", tonic_pc=11)

        self.assertEqual(cfg["scale_light"], {
            "enabled": False,
            "mode": "aeolian",
            "tonic": "B",
        })


if __name__ == "__main__":
    unittest.main()
