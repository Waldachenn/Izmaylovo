import logging
import multiprocessing as mp
import sys
from abc import abstractmethod

import gi
import setproctitle

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, Gtk
from pydbus import SessionBus

from izmaylovo.commons import DBUS_NAME_PLAYER, LOGGER_NAME, PROJECT
from izmaylovo.commons import CONFIG_KEY_DESKTOP_ICONS
from izmaylovo.player.desktop_icons import DesktopIcons
from izmaylovo.utils import ConfigUtil, gnome_desktop_icon_workaround, supports_desktop_icons

logger = logging.getLogger(LOGGER_NAME)

APP_ID = f"{PROJECT}.player"


class DummyWindow(Gtk.ApplicationWindow):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)


class BasePlayer(Gtk.Application):
    """
    <node>
    <interface name='io.github.waldachenn.izmaylovo.player'>
        <property name="mode" type="s" access="read"/>
        <property name="data_source" type="s" access="readwrite"/>
        <property name="volume" type="i" access="readwrite"/>
        <property name="is_mute" type="b" access="readwrite"/>
        <property name="is_playing" type="b" access="read"/>
        <method name='pause_playback'/>
        <method name='start_playback'/>
        <method name='quit_player'/>
    </interface>
    </node>
    """

    def __init__(self, *args, **kwargs):
        super().__init__(
            *args, application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE, **kwargs
        )
        setproctitle.setproctitle(mp.current_process().name)
        self.windows = dict()
        self.desktop_icons = DesktopIcons(self.windows)
        self._monitor_detect()

    def reload_config(self):
        self.config = ConfigUtil().load()
        self.desktop_icons.set_enabled(
            supports_desktop_icons() and self.config[CONFIG_KEY_DESKTOP_ICONS]
        )

    def do_shutdown(self):
        self.desktop_icons.set_enabled(False)
        Gtk.Application.do_shutdown(self)

    def _monitor_detect(self):
        display = Gdk.Display.get_default()
        screen = display.get_default_screen()

        for i in range(display.get_n_monitors()):
            monitor = display.get_monitor(i)
            if monitor not in self.windows:
                self.windows[monitor] = None

        screen.connect("size-changed", self._on_size_changed)
        display.connect("monitor-added", self._on_monitor_added)
        display.connect("monitor-removed", self._on_monitor_removed)

    def new_window(self, gdk_monitor):
        # Override here for different window
        # NOTE: Don't forget to set the application=self, otherwise the application will quit immediately lol
        return DummyWindow(application=self)

    def _on_size_changed(self, *args):
        logger.info("[Player] size-changed")
        for monitor in self.windows:
            rect = monitor.get_geometry()
            x, y, width, height = rect.x, rect.y, rect.width, rect.height
            window = self.windows[monitor]
            if window:
                window.set_size_request(width, height)
                window.resize(width, height)
                window.move(x, y)

    def _on_monitor_added(self, _, gdk_monitor, *args):
        logger.info("[Player] monitor-added")
        self.windows[gdk_monitor] = None
        self.do_activate()

    def _on_monitor_removed(self, _, gdk_monitor, *args):
        logger.info("[Player] monitor-removed")
        window = self.windows.pop(gdk_monitor, None)
        if window:
            if hasattr(window, "cleanup"):
                window.cleanup()
            window.destroy()

    def do_startup(self):
        Gtk.Application.do_startup(self)

    def do_activate(self):
        for monitor in self.windows:
            if not self.windows[monitor]:
                window = self.new_window(monitor)
                window.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
                rect = monitor.get_geometry()
                x, y, width, height = rect.x, rect.y, rect.width, rect.height
                window.set_size_request(width, height)
                window.move(x, y)
                self.windows[monitor] = window
            self.windows[monitor].present()
        self.desktop_icons.schedule()
        # Workaround for DING extension
        gnome_desktop_icon_workaround()

    @property
    @abstractmethod
    def mode(self):
        pass

    @property
    @abstractmethod
    def data_source(self):
        pass

    @data_source.setter
    def data_source(self, data_source):
        pass

    @property
    @abstractmethod
    def volume(self):
        pass

    @volume.setter
    def volume(self, volume):
        pass

    @property
    @abstractmethod
    def is_mute(self):
        pass

    @is_mute.setter
    def is_mute(self, is_mute):
        pass

    @property
    @abstractmethod
    def is_playing(self):
        pass

    @abstractmethod
    def pause_playback(self):
        pass

    @abstractmethod
    def start_playback(self):
        pass

    def quit_player(self):
        self.quit()


def main():
    bus = SessionBus()
    app = BasePlayer()
    try:
        bus.publish(DBUS_NAME_PLAYER, app)
    except RuntimeError as e:
        logger.error(e)
    app.run(sys.argv)


if __name__ == "__main__":
    main()
