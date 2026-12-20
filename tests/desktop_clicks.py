"""Desktop click policy. No X session or user input is required."""
import ctypes
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from izmaylovo.player.desktop_clicks import Gesture, DesktopClicks, PRESS, RELEASE, MOTION, _Pointer


class ClickTest(unittest.TestCase):
    def setUp(self):
        self.gesture = Gesture()
        self.target = Mock()
        self.target_at = Mock(return_value=self.target)
        self.clear = Mock(return_value=True)

    def feed(self, kind, button=1, device=7, xid=8, x=10, time=10, mods=0, scale=1):
        self.gesture.feed((kind, button, device, xid, x, 20, time, mods, x, 20),
                          scale, self.clear, self.target_at)

    def test_short_click_only_once(self):
        self.feed(PRESS, time=0xfffffff0, mods=2 | 16)
        self.feed(MOTION, button=0, x=12)
        self.feed(RELEASE, x=11)
        self.feed(RELEASE)
        self.target.assert_called_with("click", 11, 20)
        self.assertIsNone(self.gesture.target)

    def test_scaled_click(self):
        self.feed(PRESS, scale=2)
        self.feed(RELEASE, x=19, scale=2)
        self.target.assert_called_with("click", 19, 20)

    def test_drag_out_and_back_stays_on_first_view(self):
        self.feed(PRESS)
        self.feed(MOTION, button=0, x=60, time=25)
        self.feed(MOTION, button=0, x=80, time=30)
        self.feed(RELEASE, time=880)
        self.assertEqual(self.target.call_args_list, [
            call("press", 10, 20), call("move", 80, 20), call("release", 10, 20)])
        self.target_at.assert_called_once_with(10, 20)
        self.clear.assert_called_once()

    def test_long_hold_finishes_slider_without_click(self):
        self.feed(PRESS)
        self.feed(RELEASE, time=611)
        self.target.assert_called_with("release", 10, 20)

    def test_ignore_other_buttons_modifiers_and_cross_device_releases(self):
        for change in (dict(button=3), dict(button=2), dict(xid=9),
                       dict(device=3), dict(mods=1), dict(mods=4), dict(mods=64)):
            with self.subTest(change=change):
                self.feed(PRESS)
                self.feed(RELEASE, **change)
                self.feed(RELEASE)
                self.target.assert_called_with("cancel", 0, 0)

    def test_wheel_only_on_press_and_no_modified_input(self):
        for button in (4, 5, 6, 3):
            self.feed(PRESS, button=button)
            self.feed(RELEASE, button=button)
        self.feed(PRESS, button=4, mods=4)
        self.clear.return_value = False
        self.feed(PRESS, button=5)
        self.feed(PRESS)
        self.feed(MOTION, x=40, time=100)
        self.feed(RELEASE)
        self.assertEqual(self.target.call_args_list, [call("up", 10, 20), call("down", 10, 20)])

    def test_device_event_coordinates(self):
        data = ctypes.create_string_buffer(84)
        struct.pack_into("=BBHIHHIIIII", data, 0, 35, 131, 0, 12, 4, 9, 123, 1, 50, 42, 0)
        struct.pack_into("=iiii", data, 36, 2000 << 16, 110 << 16, 80 << 16, 60 << 16)
        struct.pack_into("=I", data, 76, 4)
        pointer = _Pointer.__new__(_Pointer)
        pointer.conn, pointer.free = None, Mock()
        pointer.poll = Mock(side_effect=[ctypes.addressof(data), 0])
        self.assertEqual(list(pointer.events()), [(4, 1, 9, 42, 80, 60, 123, 4, 2000, 110)])
        pointer.free.assert_called_once()

    @patch("izmaylovo.player.desktop_clicks.Gdk.get_default_root_window")
    def test_only_transparent_desktop_and_correct_monitor(self, root):
        root.return_value.get_scale_factor.return_value = 1
        listener = DesktopClicks.__new__(DesktopClicks)
        listener.selection = ({11}, {7})
        listener.gesture, listener.pointer, listener.target_at = Gesture(), Mock(), self.target_at
        listener.pointer.events.return_value = [
            (kind, 1, 7, xid, 80, 60, 50, 0, 2000, 110)
            for xid in [12, 11, 11] for kind in (PRESS, RELEASE)
        ]
        listener.pointer.transparent.side_effect = [False, True]
        listener._read(0, 0)
        listener.target_at.assert_called_once_with(2000, 110)
        self.target.assert_called_with("click", 2000, 110)

    def test_missing_alpha_or_pixels_of_icon_block_click(self):
        pointer = _Pointer.__new__(_Pointer)
        pointer.conn, pointer.get_image, pointer.free = None, Mock(), Mock()
        pointer.image_reply = Mock(return_value=None)
        self.assertFalse(pointer.transparent(1, 10, 20, 1))
        reply = ctypes.create_string_buffer(32 + 25 * 25 * 4)
        pointer.image_reply.return_value = ctypes.addressof(reply)
        struct.pack_into("=BBHI", reply, 0, 1, 24, 0, 625)
        self.assertFalse(pointer.transparent(1, 10, 20, 1))
        reply[1] = 32
        self.assertTrue(pointer.transparent(1, 10, 20, 1))
        struct.pack_into("=I", reply, 32, 0xff000000)
        self.assertFalse(pointer.transparent(1, 10, 20, 1))


if __name__ == "__main__":
    unittest.main()
