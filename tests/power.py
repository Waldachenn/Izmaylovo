import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from izmaylovo.power import low_battery


class DesktopPower(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bat = self.root / "BAT0"
        self.bat.mkdir()
        (self.bat / "type").write_text("Battery")
        (self.bat / "status").write_text("Discharging")
        (self.bat / "capacity").write_text("20")

    def test_inclusive_and_independent(self):
        self.assertTrue(low_battery(20, self.root))
        self.assertFalse(low_battery(19, self.root))
        self.assertTrue(low_battery(100, self.root))
        self.assertFalse(low_battery(0, self.root))

    def test_charging_or_full(self):
        for state in ("Charging", "Full", "Not charging"):
            (self.bat / "status").write_text(state)
            self.assertFalse(low_battery(100, self.root))

    def test_ignore_unavailable_and_accessories(self):
        (self.bat / "scope").write_text("Device")
        self.assertFalse(low_battery(100, self.root))
        (self.bat / "scope").write_text("System")
        (self.bat / "capacity").write_text("unknown")
        self.assertFalse(low_battery(100, self.root))


if __name__ == "__main__":
    unittest.main()
