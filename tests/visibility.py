import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from izmaylovo.player.visibility import covered_monitors, playback_target

LAYOUT = {"eDP": (760, 1440, 1920, 1080), "HDMI": (0, 0, 3440, 1440)}


class Visibility(unittest.TestCase):
    def test_move_maximize_minimize(self):
        laptop = (760, 1440, 1880, 1080)
        external = (-6, -6, 3452, 1452)
        for rects, expected in [
            ([laptop], {"eDP"}), ([external], {"HDMI"}),
            ([external, laptop], {"HDMI", "eDP"}), ([], set()),
            ([(0, 0, 3440, 2520)], {"HDMI", "eDP"}),
        ]:
            self.assertEqual(covered_monitors(LAYOUT, rects), expected)

    def test_pause_mute_and_global_overrides(self):
        self.assertEqual(playback_target(False, True, True, False, False), "play")
        self.assertEqual(playback_target(True, True, True, False, False), "pause")
        self.assertEqual(playback_target(True, False, True, False, False), "mute")
        self.assertEqual(playback_target(True, False, False, False, False), "play")
        self.assertEqual(playback_target(False, False, False, True, False), "pause")
        self.assertEqual(playback_target(False, False, False, False, True), "pause")


if __name__ == "__main__":
    unittest.main()
