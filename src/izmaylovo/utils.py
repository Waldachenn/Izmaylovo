import gettext
import json
import locale
import logging
import os
import tempfile
from pprint import pformat

import gi

gi.require_version("Wnck", "3.0")
import pydbus
from gi.repository import Gio, GLib, Wnck

from izmaylovo.commons import (
    AUTOSTART_DESKTOP_CONTENT,
    AUTOSTART_DESKTOP_CONTENT_FLATPAK,
    AUTOSTART_DESKTOP_PATH,
    AUTOSTART_DIR,
    CONFIG_DIR,
    CONFIG_KEY_DATA_SOURCE,
    CONFIG_KEY_CINNAMON_BACKGROUND,
    CONFIG_KEY_LANGUAGE,
    CONFIG_KEY_DESKTOP_FPS,
    CONFIG_KEY_SPEED,
    CONFIG_KEY_DESKTOP_THRESHOLD,
    CONFIG_KEY_LOCK_FPS,
    CONFIG_KEY_LOCK_VIDEO,
    CONFIG_KEY_LOCK_THRESHOLD,
    CONFIG_KEY_DESKTOP_ICONS,
    CONFIG_KEY_WEB_CLICKS,
    CONFIG_KEY_MUTE_WHEN_MAXIMIZED,
    CONFIG_PATH,
    CONFIG_TEMPLATE,
    CONFIG_VERSION,
    LOGGER_NAME,
    MODE_VIDEO,
    TRANSLATION_DOMAIN,
    VIDEO_WALLPAPER_DIR,
)

logger = logging.getLogger(LOGGER_NAME)


def init_translations(localedir):
    """Bind the gettext text domain for the current process.

    The forkserver children (GUI, systray) don't inherit the launcher's gettext
    setup, so each entry point binds it itself. We bind at both the C-library
    level (for GtkBuilder/.ui strings) and the Python level (for _()); missing
    catalogs simply fall back to the original strings, so this can't crash.
    """
    try:
        locale.bindtextdomain(TRANSLATION_DOMAIN, localedir)
        locale.textdomain(TRANSLATION_DOMAIN)
    except (AttributeError, OSError) as e:
        logger.debug("[i18n] C locale bind skipped: %s", e)
    gettext.bindtextdomain(TRANSLATION_DOMAIN, localedir)
    gettext.textdomain(TRANSLATION_DOMAIN)


def is_gnome():
    """
    Check if current DE is GNOME or not.
    On Ubuntu 20.04, $XDG_CURRENT_DESKTOP = ubuntu:GNOME
    On Fedora 34, $XDG_CURRENT_DESKTOP = GNOME
    Hence we do the detection by looking for the word "gnome"
    """
    return "gnome" in str(os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()


def is_wayland():
    """
    Check if current session is Wayland or not.
    $XDG_SESSION_TYPE = x11 | wayland
    """
    return os.environ.get("XDG_SESSION_TYPE") == "wayland"


def is_cinnamon():
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")
    return bool({"x-cinnamon", "cinnamon"}.intersection(desktop))


def supports_desktop_icons():
    return is_cinnamon() and not is_wayland()


def is_flatpak():
    """
    Check if Izmaylovo is a Flatpak
    Reference:
    https://gitlab.gnome.org/jrb/crosswords/-/blob/master/src/crosswords-init.c#L179
    """
    return os.path.isfile("/.flatpak-info")


def setup_autostart(autostart):
    if is_flatpak():
        """
        Use portal to autostart for Flatpak
        Documentation:
        https://libportal.org/method.Portal.request_background.html
        https://libportal.org/method.Portal.request_background_finish.html
        """

        gi.require_version("Xdp", "1.0")
        from gi.repository import Xdp

        xdp = Xdp.Portal.new()

        # Request Autostart
        xdp.request_background(
            None,  # parent
            "Autostart Izmaylovo in background",  # reason
            ["izmaylovo", "-b"],  # commandline
            Xdp.BackgroundFlags.AUTOSTART if autostart else Xdp.BackgroundFlags.NONE,  # flags
            None,  # cancellable
            lambda portal, result, user_data: logger.debug(
                f"[Utils] autostart={autostart}, request_background sucess={portal.request_background_finish(result)}"
            ),  # callback
            None,  # user_data
        )

    os.makedirs(AUTOSTART_DIR, exist_ok=True)
    logger.debug(f"[Utils] autostart={autostart}, path={AUTOSTART_DESKTOP_PATH}")
    if autostart:
        with open(AUTOSTART_DESKTOP_PATH, mode="w") as f:
            if is_flatpak():
                # Write files to the sandbox as well, for the following reasons:
                # (1) So that we know if autostart is enabled by looking the file in sandbox
                # (2) Acts as a fallback in case the portal doesn't work
                f.write(AUTOSTART_DESKTOP_CONTENT_FLATPAK)
            else:
                f.write(AUTOSTART_DESKTOP_CONTENT)
    else:
        if os.path.isfile(AUTOSTART_DESKTOP_PATH):
            os.remove(AUTOSTART_DESKTOP_PATH)


def get_video_paths():
    file_list = []
    for filename in os.listdir(VIDEO_WALLPAPER_DIR):
        filepath = os.path.join(VIDEO_WALLPAPER_DIR, filename)
        file = Gio.file_new_for_path(filepath)
        info = file.query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
        mime_type = info.get_content_type()
        if "video" in mime_type:
            file_list.append(filepath)
    return sorted(file_list)


"""
GNOME extension utils
"""


def gnome_extension_is_enabled(extension_name: str):
    gnome_ext = pydbus.SessionBus().get("org.gnome.Shell.Extensions")
    info: dict = gnome_ext.GetExtensionInfo(extension_name)
    return info["state"] == 1  # ENABLE = 1


def gnome_extension_set_enable(extension_name: str):
    gnome_ext = pydbus.SessionBus().get("org.gnome.Shell.Extensions")
    success: bool = gnome_ext.EnableExtension(extension_name)
    return success


def gnome_extension_set_disable(extension_name: str):
    gnome_ext = pydbus.SessionBus().get("org.gnome.Shell.Extensions")
    success: bool = gnome_ext.DisableExtension(extension_name)
    return success


def gnome_extension_is_installed(extension_name: str):
    gnome_ext = pydbus.SessionBus().get("org.gnome.Shell.Extensions")
    installed: dict = gnome_ext.ListExtensions()
    return extension_name in installed.keys()


def gnome_desktop_icon_workaround():
    """
    Workaround for GNOME desktop icon extensions not displaying the icons on top of Izmaylovo.
    Call this right after the wallpaper is shown.
    """
    if not is_gnome():
        return
    extension_list = [
        "ding@rastersoft.com",
        "desktopicons-neo@darkdemon",
        "gtk4-ding@smedius.gitlab.com",
        "zorin-desktop-icons@zorinos.com",
    ]
    for ext in extension_list:
        # Check if installed and enabled
        if gnome_extension_is_installed(ext) and gnome_extension_is_enabled(ext):
            # Reload the extension
            logger.info(f"[Utils] Apply workaround for {ext}")
            gnome_extension_set_disable(ext)
            gnome_extension_set_enable(ext)


"""
Handlers
"""


class ActiveHandler:
    """
    Handler for monitoring screen lock
    GNOME:
    https://gitlab.gnome.org/GNOME/gnome-shell/-/blob/main/data/dbus-interfaces/org.gnome.ScreenSaver.xml
    Cinamon:
    https://github.com/linuxmint/cinnamon-screensaver/blob/master/libcscreensaver/org.cinnamon.ScreenSaver.xml
    Freedesktop:
    https://github.com/KDE/kscreenlocker/blob/master/dbus/org.freedesktop.ScreenSaver.xml
    """

    def __init__(self, on_active_changed: callable):
        self.session_bus = pydbus.SessionBus()
        self.proxies = []
        self.signal_subscriptions = []

        screensaver_list = [
            "org.gnome.ScreenSaver",
            "org.cinnamon.ScreenSaver",
            "org.freedesktop.ScreenSaver",
        ]
        for s in screensaver_list:
            try:
                proxy = self.session_bus.get(s)
                # Store proxy reference to prevent garbage collection
                self.proxies.append(proxy)
                subscription = proxy.ActiveChanged.connect(on_active_changed)
                self.signal_subscriptions.append((proxy, subscription))
            except GLib.Error:
                pass

    def cleanup(self):
        """Cleanup signal subscriptions"""
        # pydbus has no disconnect; connections drop when the proxies are GC'd
        self.signal_subscriptions.clear()
        self.proxies.clear()


class EndSessionHandler:
    """
    Handler for monitoring end session
    References:
    https://github.com/backloop/gendsession

    PrepareForShutdown() signal from logind is not handled
    https://gitlab.gnome.org/GNOME/gnome-shell/-/issues/787
    """

    def __init__(self, on_end_session: callable):
        self.on_end_session = on_end_session

        if is_gnome():
            session_bus = pydbus.SessionBus()
            proxy = session_bus.get("org.gnome.SessionManager")
            client_id = proxy.RegisterClient("", "")
            self.session_client = session_bus.get("org.gnome.SessionManager", client_id)
            self.session_client.QueryEndSession.connect(self.__query_end_session_handler_gnome)
            self.session_client.EndSession.connect(self.__end_session_handler_gnome)
        else:
            system_bus = pydbus.SystemBus()
            proxy = system_bus.get(".login1")
            proxy.PrepareForShutdown.connect(self.__end_session_handler)

    def __end_session_response_gnome(self, ok=True):
        if ok:
            self.session_client.EndSessionResponse(True, "")
        else:
            self.session_client.EndSessionResponse(False, "Not ready")

    def __query_end_session_handler_gnome(self, flags):
        # Ignore flags, always agree on the QueryEndSesion
        self.__end_session_response_gnome(True)

    def __end_session_handler_gnome(self, flags):
        logger.debug("[EndSessionHandler] called")
        self.on_end_session()
        self.__end_session_response_gnome(True)

    def __end_session_handler(self, *_):
        logger.debug("[EndSessionHandler] called")
        self.on_end_session()


class WindowHandler:
    """Track visible maximized/fullscreen windows on the current X11 workspace."""

    def __init__(self, on_window_state_changed):
        from gi.repository import Gdk

        self.callback = on_window_state_changed
        self.screen = Wnck.Screen.get_default()
        self.screen.force_update()
        self.gdk_screen = Gdk.Screen.get_default()
        self.pending = None
        self.window_handlers = {}
        self.handlers = [
            (self.screen, self.screen.connect("window-opened", self._opened)),
            (self.screen, self.screen.connect("window-closed", self._closed)),
            (self.screen, self.screen.connect("active-workspace-changed", self.schedule)),
            (self.gdk_screen, self.gdk_screen.connect("monitors-changed", self.schedule)),
        ]
        for window in self.screen.get_windows():
            self._watch(window)
        self.evaluate()

    def _watch(self, window):
        if window not in self.window_handlers:
            self.window_handlers[window] = [
                window.connect(signal, self.schedule)
                for signal in ("state-changed", "geometry-changed", "workspace-changed")
            ]

    def _opened(self, screen, window):
        self._watch(window)
        self.schedule()

    def _closed(self, screen, window):
        for handler in self.window_handlers.pop(window, []):
            window.disconnect(handler)
        self.schedule()

    def schedule(self, *_):
        if self.pending is None:
            self.pending = GLib.timeout_add(100, self.evaluate)

    def evaluate(self):
        self.pending = None
        workspace = self.screen.get_active_workspace()
        rectangles = []
        for window in self.screen.get_windows():
            if window.get_window_type() in (Wnck.WindowType.DESKTOP, Wnck.WindowType.DOCK):
                continue
            if window.is_minimized() or not (window.is_maximized() or window.is_fullscreen()):
                continue
            if workspace is not None and not window.is_on_workspace(workspace):
                continue
            rectangles.append(tuple(window.get_geometry()))
        self.callback(rectangles)
        return GLib.SOURCE_REMOVE

    def cleanup(self):
        if self.pending is not None:
            GLib.source_remove(self.pending)
        for obj, handler in self.handlers:
            obj.disconnect(handler)
        for window, handlers in self.window_handlers.items():
            for handler in handlers:
                window.disconnect(handler)
        self.window_handlers.clear()


class ConfigUtil:
    def generate_template(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        self.save(CONFIG_TEMPLATE)

    @staticmethod
    def _check(config: dict):
        """Check if the config is valid"""
        is_all_keys_match = all(key in config for key in CONFIG_TEMPLATE)
        is_version_match = config.get("version") == CONFIG_VERSION
        return is_all_keys_match and is_version_match

    def _invalid(self):
        logger.debug("[Config] Invalid. A new config will be generated.")
        self.generate_template()
        return CONFIG_TEMPLATE

    def _migrateV3To4(self, config: dict):
        logger.debug("[Config] Migration from version 3 to 4.")
        curr_data_source = config["data_source"]
        config["data_source"] = CONFIG_TEMPLATE[CONFIG_KEY_DATA_SOURCE]
        config["data_source"]["Default"] = curr_data_source
        config["is_pause_when_maximized"] = config["is_detect_maximized"]
        del config["is_detect_maximized"]
        config["is_mute_when_maximized"] = CONFIG_TEMPLATE[CONFIG_KEY_MUTE_WHEN_MAXIMIZED]
        config["version"] = 4
        # save config file
        self.save(config)

    def _checkMissingMonitors(self, old_config: dict, template: dict):
        # Extract the monitors from both configurations
        old_monitors = old_config.get("data_source", {}).keys()
        template_monitors = template.get("data_source", {}).keys()
        # Find monitors in the template that are not in the old configuration
        missing_monitors = set(template_monitors) - set(old_monitors)
        if len(missing_monitors) > 0:
            logger.warning(
                f"[Config] There are missing {len(missing_monitors)} monitors in config. Creating default one"
            )
            self._createMissingMonitors(missing_monitors, old_config)

    def _createMissingMonitors(self, keys: set, config: dict):
        # we will set to Default new monitor sources
        for key in keys:
            config["data_source"][key] = config["data_source"]["Default"]
        self.save(config)

    def _checkDefaultSource(self, config: dict):
        # Check if the 'Default' source is empty
        default_source = config["data_source"].get("Default", "")
        mode = config.get("mode")
        if mode == MODE_VIDEO and not os.path.isfile(default_source):
            logger.warning(
                "[Config] Default source is empty or not a valid file. Setting to the first on available."
            )

            # Get all values from the 'data_source' dictionary
            values = list(config["data_source"].values())
            # If there are no values in 'data_source', return early
            if not values:
                return

            # Set the 'Default' source to the first value available
            for value in values:
                if len(value) > 0 and os.path.isfile(value):
                    config["data_source"]["Default"] = value
                    self.save(config)
                    break

    def load(self):
        if os.path.isfile(CONFIG_PATH):
            with open(CONFIG_PATH) as f:
                json_str = f.read()
                try:
                    config = json.loads(json_str)
                    # migration to version 4 for data_source type change
                    if config.get("version") <= 3 and CONFIG_VERSION >= 4:
                        self._migrateV3To4(config)
                    # New fields are additive so older profiles retain their videos.
                    missing = {
                        CONFIG_KEY_LANGUAGE, CONFIG_KEY_SPEED, CONFIG_KEY_DESKTOP_FPS, CONFIG_KEY_DESKTOP_THRESHOLD,
                        CONFIG_KEY_DESKTOP_ICONS, CONFIG_KEY_CINNAMON_BACKGROUND,
                        CONFIG_KEY_WEB_CLICKS,
                        CONFIG_KEY_LOCK_VIDEO, CONFIG_KEY_LOCK_THRESHOLD, CONFIG_KEY_LOCK_FPS,
                    } - config.keys()
                    for key in missing:
                        config[key] = CONFIG_TEMPLATE[key]
                    for key, lo, hi in (
                        (CONFIG_KEY_SPEED, 10, 200),
                        (CONFIG_KEY_LOCK_FPS, 1, 60), (CONFIG_KEY_DESKTOP_FPS, 1, 60),
                        (CONFIG_KEY_LOCK_THRESHOLD, 0, 100), (CONFIG_KEY_DESKTOP_THRESHOLD, 0, 100),
                    ):
                        if type(config[key]) is not int or not lo <= config[key] <= hi:
                            config[key] = CONFIG_TEMPLATE[key]
                            missing.add(key)
                    if config[CONFIG_KEY_LANGUAGE] not in ("ru", "en"):
                        config[CONFIG_KEY_LANGUAGE] = CONFIG_TEMPLATE[CONFIG_KEY_LANGUAGE]
                        missing.add(CONFIG_KEY_LANGUAGE)
                    if missing and self._check(config):
                        self.save(config)
                    self._checkDefaultSource(config)
                    self._checkMissingMonitors(config, CONFIG_TEMPLATE)
                    if self._check(config):
                        logs = []
                        logs.append("--------- Config ---------")
                        logs.append(pformat(config, indent=3))
                        logs.append("--------------------------")
                        logs_str = "\n".join(logs)
                        logger.debug(f"[Config] Loaded {CONFIG_PATH}\n{logs_str}")
                        return config
                except json.decoder.JSONDecodeError:
                    logger.debug("[Config] JSONDecodeError")
        return self._invalid()

    def save(self, config):
        old_config = None
        if os.path.isfile(CONFIG_PATH):
            with open(CONFIG_PATH) as f:
                json_str = f.read()
                try:
                    old_config = json.loads(json_str)
                    if not self._check(old_config):
                        old_config = None
                except json.decoder.JSONDecodeError:
                    old_config = None
        # Skip if the config is identical
        if old_config == config:
            return
        # Readers include the lock-screen extension. Never expose a partial JSON file.
        with tempfile.NamedTemporaryFile("w", dir=CONFIG_DIR, delete=False) as f:
            json.dump(config, f, indent=3)
            f.write("\n")
        os.replace(f.name, CONFIG_PATH)
        logger.debug("[Config] Saved %s", CONFIG_PATH)
