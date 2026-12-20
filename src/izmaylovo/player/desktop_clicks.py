"""Handle clicks, sliders and scrolling on transparent parts of Nemo's desktop on X11.

Nemo owns the desktop and keeps its normal GTK pointer grab. Select XI2
events only on its desktop windows, on the underlying pointing devices
rather than the master pointer that GTK grabs. No root input subscription,
keyboard events, or changes to the input regions of other applications.
"""
import ctypes as C
import logging
import struct
import sys

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, GLib, Wnck

log = logging.getLogger("Izmaylovo")
PRESS, RELEASE, MOTION = 4, 5, 6
# Shift, Ctrl, Alt, Super, etc. Ignore Caps Lock and Num Lock.
MODIFIERS = 0xff & ~(2 | 16)
# xcb_input_button_press_event_t through mods.effective, including XCB's
# full_sequence field after the first 32 wire bytes. XI_Motion and Release
# share this layout. Coordinates are signed 16.16 fixed-point device pixels.
_DEVICE_EVENT = struct.Struct("=4xIHHII4xI8xiiii24xI")


class Gesture:
    """Keep the original desktop and web view until release, even on a drag."""
    def __init__(self):
        self.target = None

    def cancel(self):
        if self.target:
            self.target("cancel", 0, 0)
            self.target = None

    def feed(self, event, scale, transparent, target_at):
        kind, button, device, xid, x, y, time, mods, rx, ry = event
        if mods & MODIFIERS:
            self.cancel()
            return
        if kind == PRESS:
            self.cancel()
            if button not in (1, 4, 5) or not transparent(xid, x, y, scale):
                return
            target = target_at(rx, ry)
            if not target:
                return
            if button in (4, 5):
                target("up" if button == 4 else "down", rx, ry)
                return
            self.target = target
            self.source = device, xid
            self.start = rx, ry, time
            self.last_move = time
            self.dragged = False
            target("press", rx, ry)
            return
        if not self.target:
            return
        if self.source != (device, xid) or (kind == RELEASE and button != 1):
            self.cancel()
            return
        left, top, start = self.start
        self.dragged |= max(abs(rx - left), abs(ry - top)) > 5 * scale
        if kind == MOTION:
            # Limit IPC on fast mice. The release always carries the final value.
            if ((time - self.last_move) & 0xffffffff) >= 16:
                self.target("move", rx, ry)
                self.last_move = time
        elif kind == RELEASE:
            click = not self.dragged and ((time - start) & 0xffffffff) <= 500
            self.target("click" if click else "release", rx, ry)
            self.target = None


def _function(library, name, result, *args):
    func = getattr(library, name)
    func.restype = result
    func.argtypes = args
    return func


class _Pointer:
    """Small libxcb binding. Use our own connection, never drain GTK's queue."""
    def __init__(self, xids, devices):
        ptr, u32, u16 = C.c_void_p, C.c_uint32, C.c_uint16
        core = C.CDLL("libxcb.so.1")
        xi = C.CDLL("libxcb-xinput.so.0")
        self.free = _function(C.CDLL(None), "free", None, ptr)
        self.close_display = _function(core, "xcb_disconnect", None, ptr)
        self.poll = _function(core, "xcb_poll_for_event", ptr, ptr)
        self.get_image = _function(core, "xcb_get_image", u32, ptr, C.c_uint8, u32,
                                   C.c_int16, C.c_int16, u16, u16, u32)
        self.image_reply = _function(core, "xcb_get_image_reply", ptr, ptr, u32, ptr)
        select = _function(xi, "xcb_input_xi_select_events_checked", u32, ptr, u32, u16, ptr)
        check = _function(core, "xcb_request_check", ptr, ptr, u32)
        negotiate = _function(xi, "xcb_input_xi_query_version", u32, ptr, u16, u16)
        reply = _function(xi, "xcb_input_xi_query_version_reply", ptr, ptr, u32, ptr)
        fd = _function(core, "xcb_get_file_descriptor", C.c_int, ptr)
        self.conn = _function(core, "xcb_connect", ptr, ptr, ptr)(None, None)
        try:
            self.fd = fd(self.conn)
            version = reply(self.conn, negotiate(self.conn, 2, 0), None)
            if not version:
                raise OSError("XI2 unavailable")
            self.free(version)
            # xcb_input_event_mask_t followed by one 32-bit mask per pointer.
            bits = (1 << PRESS) | (1 << RELEASE) | (1 << MOTION)
            masks = b"".join(struct.pack("=HHI", device, 1, bits) for device in devices)
            for xid in xids:
                error = check(self.conn, select(self.conn, xid, len(devices), masks))
                if error:
                    self.free(error)
                    raise OSError("Cannot select Nemo pointer events")
        except Exception:
            self.close()
            raise

    def close(self):
        self.close_display(self.conn)

    def events(self):
        while event := self.poll(self.conn):
            try:
                if C.c_ubyte.from_address(event).value != 35:  # XCB_GE_GENERIC
                    continue
                length = C.c_uint32.from_address(event + 4).value
                if 36 + 4 * length < _DEVICE_EVENT.size:
                    continue
                (_, kind, device, time, button, xid, root_x, root_y, x, y,
                 mods) = _DEVICE_EVENT.unpack(C.string_at(event, _DEVICE_EVENT.size))
                if kind not in (PRESS, RELEASE, MOTION):
                    continue
                yield (kind, button, device, xid, x >> 16, y >> 16, time, mods,
                       root_x >> 16, root_y >> 16)
            finally:
                self.free(event)

    def transparent(self, xid, x, y, scale):
        # Only the alpha plane of a small patch of Nemo. Include a safety
        # margin for the transparent holes in icons and gaps in their labels.
        radius = 12 * scale
        width = 2 * radius + 1
        cookie = self.get_image(self.conn, 2, xid, x - radius, y - radius,
                                width, width, 0xff000000)
        reply = self.image_reply(self.conn, cookie, None)
        if not reply:
            return False
        try:
            _, depth, _, length = struct.unpack("=BBHI", C.string_at(reply, 8))
            if depth != 32 or length != width * width:
                return False
            pixels = C.string_at(reply + 32, length * 4)
            alpha = 3 if sys.byteorder == "little" else 0
            return not any(pixels[alpha::4])
        finally:
            self.free(reply)


class DesktopClicks:
    """One desktop listener for all active web monitors in the player."""
    def __init__(self, target_at):
        gi.require_version("GdkX11", "3.0")
        from gi.repository import GdkX11  # noqa: F401

        self.target_at = target_at
        self.gesture = Gesture()
        self.screen = Wnck.Screen.get_default()
        self.seat = Gdk.Display.get_default().get_default_seat()
        self.screen.force_update()
        self.handlers = [
            (owner, owner.connect(signal, self.refresh))
            for owner, signals in ((self.screen, ("window-opened", "window-closed")),
                                   (self.seat, ("device-added", "device-removed")))
            for signal in signals
        ]
        self.selection = None
        self.pointer = None
        self.watch = None
        self.refresh()

    def refresh(self, *_):
        from gi.repository import GdkX11

        xids = {w.get_xid() for w in self.screen.get_windows()
                if w.get_window_type() == Wnck.WindowType.DESKTOP
                and (w.get_class_group_name() or "").lower() == "nemo-desktop"}
        devices = {d.get_property("device-id")
                   for d in self.seat.get_slaves(Gdk.SeatCapabilities.POINTER)
                   if isinstance(d, GdkX11.X11DeviceXI2)}
        devices -= {0, 1}  # XIAllDevices and XIAllMasterDevices
        if self.selection == (xids, devices):
            return
        self._stop()
        if xids and devices:
            try:
                self.pointer = _Pointer(xids, devices)
            except (OSError, AttributeError) as error:
                log.warning("Web desktop clicks unavailable: %s", error)
                return
            self.selection = xids, devices
            self.watch = GLib.io_add_watch(
                self.pointer.fd, GLib.PRIORITY_DEFAULT,
                GLib.IO_IN | GLib.IO_ERR | GLib.IO_HUP, self._read,
            )

    def _read(self, fd, condition):
        if condition & (GLib.IO_ERR | GLib.IO_HUP):
            self.watch = None
            self._stop()
            return GLib.SOURCE_REMOVE
        for event in self.pointer.events():
            kind, _, device, xid = event[:4]
            if kind == MOTION and not self.gesture.target:
                continue
            if xid not in self.selection[0] or device not in self.selection[1]:
                continue
            scale = Gdk.get_default_root_window().get_scale_factor()
            self.gesture.feed(event, scale, self.pointer.transparent, self.target_at)
        return GLib.SOURCE_CONTINUE

    def _stop(self):
        self.gesture.cancel()
        if self.watch is not None:
            GLib.source_remove(self.watch)
            self.watch = None
        if self.pointer:
            self.pointer.close()
            self.pointer = self.selection = None

    def close(self):
        self._stop()
        for owner, handler in self.handlers:
            owner.disconnect(handler)
        self.handlers.clear()
