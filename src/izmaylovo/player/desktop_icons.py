"""Keep Nemo above only this player's desktop windows on Cinnamon/X11."""
import logging
import os

import gi

gi.require_version("Wnck", "3.0")
from gi.repository import Gio, GLib, Wnck

logger = logging.getLogger("Izmaylovo")


class DesktopIcons:
    def __init__(self, windows):
        self.windows = windows
        self.screen = None
        self.handlers = []
        self.pending = None

    def set_enabled(self, enabled):
        if not enabled:
            if self.pending is not None:
                GLib.source_remove(self.pending)
                self.pending = None
            for handler in self.handlers:
                self.screen.disconnect(handler)
            self.handlers.clear()
            self.screen = None
        elif self.screen is None:
            # Load the X11 backend only in a supported session.
            gi.require_version("GdkX11", "3.0")
            from gi.repository import GdkX11  # noqa: F401

            self.screen = Wnck.Screen.get_default()
            if self.screen is None:
                return
            for signal in ("window-opened", "window-stacking-changed"):
                self.handlers.append(self.screen.connect(signal, self.schedule))
            self.screen.force_update()
            self.schedule()

    def schedule(self, *_):
        if self.screen is not None and self.pending is None:
            self.pending = GLib.timeout_add(350, self.check)

    def check(self):
        self.pending = None
        own = set()
        for widget in self.windows.values():
            if widget and widget.get_mapped():
                window = widget.get_window()
                own.add(window.get_xid())

        # Wnck lists windows from bottom to top. Ignore panels, dialogs and
        # other wallpaper applications, even if they have the same WM_CLASS.
        covered = []
        seen_nemo = False
        for win in self.screen.get_windows_stacked():
            if win.get_window_type() != Wnck.WindowType.DESKTOP:
                continue
            if (win.get_class_group_name() or "").lower() == "nemo-desktop":
                seen_nemo = True
            elif seen_nemo and win.get_xid() in own:
                covered.append(win.get_xid())
        if covered:
            self.lower_wallpapers(covered)
        return GLib.SOURCE_REMOVE

    @staticmethod
    def lower_wallpapers(xids):
        # Muffin can ignore XLowerWindow on managed desktop windows. Ask the
        # compositor itself. Only numeric XIDs enter this fixed expression.
        ids = ",".join(str(int(xid)) for xid in xids)
        expression = (
            "global.get_window_actors().map(a=>a.meta_window)"
            ".filter(w=>w.get_window_type()===imports.gi.Meta.WindowType.DESKTOP"
            ' && w.get_wm_class()==="Izmaylovo"'
            f" && [{ids}].includes(w.get_xwindow())).forEach(w=>w.lower())"
        )
        command = [
            "gdbus", "call", "--session", "--timeout", "2",
            "--dest", "org.Cinnamon", "--object-path", "/org/Cinnamon",
            "--method", "org.Cinnamon.Eval", expression,
        ]
        if os.path.isfile("/.flatpak-info"):
            command = ["flatpak-spawn", "--host", *command]
        try:
            flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
            proc = Gio.Subprocess.new(command, flags)
            proc.communicate_utf8_async(None, None, DesktopIcons._finished)
        except GLib.Error as error:
            logger.warning("Cannot contact Cinnamon: %s", error)

    @staticmethod
    def _finished(proc, result):
        try:
            _, output, error = proc.communicate_utf8_finish(result)
            if not proc.get_successful() or not output.startswith("(true,"):
                logger.warning("Cinnamon could not lower wallpaper: %s", error or output)
        except GLib.Error as error:
            logger.warning("Cinnamon request failed: %s", error)
