import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gi.repository import GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from izmaylovo.background import CinnamonBackground, render, settings_for


class TestBackground(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bg = CinnamonBackground(tmp.name)
        self.frames = [("eDP", self.bg.directory / "frame-city.jpg"),
                       ("HDMI-A-0", self.bg.directory / "frame-snow.jpg")]

    def test_connector_mapping_and_default(self):
        with patch("izmaylovo.background.frame", side_effect=lambda d, v, r: d / v):
            result = render(self.bg.directory, ["HDMI-A-0", "eDP", "DP"],
                            {"eDP": "city", "HDMI-A-0": "snow", "Default": "lake"}, 0)
        self.assertEqual([p.name for _, p in result], ["snow", "city", "lake"])
        mode, value = settings_for(result)
        self.assertEqual(mode, "'independent'")
        rows = GLib.Variant.parse(None, value, None, None).unpack()
        self.assertEqual([(r["connector"], r["index"]) for r in rows],
                         [("HDMI-A-0", 0), ("eDP", 1), ("DP", 2)])

    def test_restore_after_repeated_changes(self):
        original = ["'mirror'", "@aa{sv} []"]
        with patch("izmaylovo.background.read_settings", side_effect=[
            original, settings_for(self.frames), settings_for(self.frames[:1])
        ]), patch("izmaylovo.background.apply_settings") as apply:
            self.bg._publish(0, self.frames)
            self.bg._publish(0, self.frames[:1])
            self.bg.restore()
            apply.assert_called_with(original)
            self.assertFalse(self.bg.backup.exists())

    def test_keep_manual_change_and_drop_stale_result(self):
        with patch("izmaylovo.background.read_settings", return_value=["'mirror'", "@aa{sv} []"]), \
                patch("izmaylovo.background.apply_settings") as apply:
            self.bg._publish(0, self.frames)
            self.bg.update([], None, 0)
            self.bg._publish(0, self.frames)
            apply.assert_called_once_with(settings_for(self.frames))


if __name__ == "__main__":
    unittest.main()
