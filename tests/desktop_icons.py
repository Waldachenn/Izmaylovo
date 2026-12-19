"""Exercise the stacking policy without a running window manager."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from izmaylovo.player.desktop_icons import DesktopIcons, Wnck


def window(xid, name):
    win = Mock()
    win.get_xid.return_value = xid
    win.get_window_type.return_value = Wnck.WindowType.DESKTOP
    win.get_class_group_name.return_value = name
    return win


class DesktopIconsTest(unittest.TestCase):
    def setUp(self):
        self.nemo = window(1, "Nemo-desktop")
        self.bg = window(2, "Izmaylovo")
        self.other = window(3, "Izmaylovo")
        self.widget = Mock()
        self.widget.get_window.return_value = self.bg
        self.guard = DesktopIcons({0: self.widget})
        self.guard.screen = Mock()
        self.guard.lower_wallpapers = Mock()

    def check_stack(self, *windows):
        self.guard.screen.get_windows_stacked.return_value = windows
        self.guard.check()

    def test_only_own_wallpaper_above_nemo(self):
        self.check_stack(self.nemo, self.bg, self.other)
        self.guard.lower_wallpapers.assert_called_once_with([2])
        self.other.lower.assert_not_called()
        self.nemo.lower.assert_not_called()

    def test_already_below_or_no_desktop(self):
        self.check_stack(self.bg, self.nemo)
        self.nemo.get_window_type.return_value = Wnck.WindowType.NORMAL
        self.check_stack(self.nemo, self.bg)
        self.check_stack(self.bg)
        self.guard.lower_wallpapers.assert_not_called()

    def test_disable_cancels_pending_check(self):
        screen = self.guard.screen
        self.guard.handlers = [1, 2]
        with patch("izmaylovo.player.desktop_icons.GLib") as glib:
            self.guard.schedule()
            self.guard.schedule()
            glib.timeout_add.assert_called_once()
            self.guard.set_enabled(False)
            glib.source_remove.assert_called_once()
            self.guard.schedule()
            glib.timeout_add.assert_called_once()
            self.assertEqual(screen.disconnect.call_count, 2)


if __name__ == "__main__":
    unittest.main()
