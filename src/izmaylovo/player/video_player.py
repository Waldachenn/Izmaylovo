import ctypes
import glob
import logging
import os
import pathlib
import random
import subprocess
import sys
import time
from threading import Timer

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
import vlc
from gi.repository import Gdk, Gio, GLib, Gtk
from PIL import Image, ImageFilter
from pydbus import SessionBus

from izmaylovo.commons import (
    CONFIG_DIR,
    CONFIG_KEY_DATA_SOURCE,
    CONFIG_KEY_DESKTOP_FPS,
    CONFIG_KEY_WEB_CLICKS,
    CONFIG_KEY_SPEED,
    CONFIG_KEY_FADE_DURATION_SEC,
    CONFIG_KEY_FADE_INTERVAL,
    CONFIG_KEY_MODE,
    CONFIG_KEY_MUTE,
    CONFIG_KEY_MUTE_WHEN_MAXIMIZED,
    CONFIG_KEY_PAUSE_WHEN_MAXIMIZED,
    CONFIG_KEY_STATIC_WALLPAPER,
    CONFIG_KEY_VOLUME,
    DBUS_NAME_PLAYER,
    LOGGER_NAME,
    MODE_STREAM,
    MODE_VIDEO,
)
from izmaylovo.menu import build_menu
from izmaylovo.player.base_player import BasePlayer
from izmaylovo.player.desktop_clicks import DesktopClicks
from izmaylovo.player.scene import SceneWindow
from izmaylovo.player.web_scene import WebSceneWindow
from izmaylovo import workshop
from izmaylovo.player.visibility import covered_monitors, playback_target
from izmaylovo.utils import (
    ActiveHandler,
    is_flatpak,
    is_gnome,
    is_wayland,
    supports_desktop_icons,
)
from izmaylovo.yt_utils import get_best_audio, get_formats, get_optimal_video

logger = logging.getLogger(LOGGER_NAME)

if is_wayland():
    # TODO: Window event monitoring for GNOME Wayland is broken
    class WindowHandler:
        def __init__(self, _: callable):
            pass
else:
    from izmaylovo.utils import WindowHandler


class Fade:
    def __init__(self):
        self.timer = None
        self.is_active = False

    def start(
        self,
        cur,
        target,
        step,
        fade_interval,
        update_callback: callable = None,
        complete_callback: callable = None,
    ):
        # Cancel any existing timer first
        self.cancel()
        self.is_active = True
        self._fade_step(cur, target, step, fade_interval, update_callback, complete_callback)

    def _fade_step(self, cur, target, step, fade_interval, update_callback, complete_callback):
        if not self.is_active:
            return

        new_cur = cur + step
        if step == 0 or (step < 0 and new_cur <= target) or (step > 0 and new_cur >= target):
            new_cur = target
            if update_callback:
                update_callback(int(new_cur))
            if complete_callback:
                complete_callback()
            self.is_active = False
        else:
            if update_callback:
                update_callback(int(new_cur))
            self.timer = Timer(
                fade_interval,
                self._fade_step,
                args=[new_cur, target, step, fade_interval, update_callback, complete_callback],
            )
            self.timer.daemon = True  # Make timer daemon to prevent blocking shutdown
            self.timer.start()

    def cancel(self):
        self.is_active = False
        if self.timer:
            self.timer.cancel()
            self.timer = None


class VLCWidget(Gtk.DrawingArea):
    """
    Simple VLC widget.
    Its player can be controlled through the 'player' attribute, which
    is a vlc.MediaPlayer() instance.
    """

    __gtype_name__ = "VLCWidget"

    def __init__(self, width, height, fps):
        Gtk.DrawingArea.__init__(self)

        # Spawn a VLC instance and create a new media player to embed.
        # Some options need to be specified when instantiating VLC.
        # --no-disable-screensaver: Allow screensaver.
        # --aout=pulse: Force PulseAudio output. VLC's PipeWire audio-output
        #   plugin segfaults (pw_thread_loop_lock) when multiple instances are
        #   active, e.g. one per monitor. See the Flatpak, which uses Pulse too.
        vlc_options = [
            "--no-disable-screensaver", "--aout=pulse",
            "--video-filter=fps", f"--fps-fps={fps}",
        ]
        self.instance = vlc.Instance(vlc_options)
        self.player = self.instance.media_player_new()

        def handle_embed(*args):
            self.player.set_xwindow(self.get_window().get_xid())
            return True

        # Embed and set size.
        self.connect("realize", handle_embed)
        self.set_size_request(width, height)

    def cleanup(self):
        """Cleanup VLC resources to prevent memory leaks"""
        try:
            if self.player:
                self.player.stop()
                self.player.release()
                self.player = None
            if self.instance:
                self.instance.release()
                self.instance = None
        except Exception as e:
            logger.warning(f"[VLCWidget] Cleanup error: {e}")


class PlayerWindow(Gtk.ApplicationWindow):
    def __init__(self, name, width, height, fps, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Setup a VLC widget given the provided width and height.
        self.width = width
        self.height = height
        self.name = name
        self.__vlc_widget = VLCWidget(width, height, fps)
        self.add(self.__vlc_widget)
        self.__vlc_widget.show()

        # These are to allow us to right click. VLC can't hijack mouse input, and probably not key inputs either in
        # Case we want to add keyboard shortcuts later on.
        self.__vlc_widget.player.video_set_mouse_input(False)
        self.__vlc_widget.player.video_set_key_input(False)

        # A timer that handling fade-in/out
        self.fade = Fade()
        self.pause_retry = None

        self.menu = None
        self.connect("button-press-event", self._on_button_press_event)

    def _cancel_pause(self):
        if self.pause_retry is not None:
            GLib.source_remove(self.pause_retry)
            self.pause_retry = None

    def play(self):
        self._cancel_pause()
        self.__vlc_widget.player.play()
        app = self.get_application()
        if app.mode == MODE_VIDEO:
            self.__vlc_widget.player.set_rate(app.config[CONFIG_KEY_SPEED] / 100)

    def play_fade(self, target, fade_duration_sec, fade_interval):
        self.play()
        cur = 0
        step = (target - cur) / (fade_duration_sec / fade_interval)
        self.fade.cancel()
        self.fade.start(
            cur=cur,
            target=target,
            step=step,
            fade_interval=fade_interval,
            update_callback=self.set_volume,
        )

    def is_playing(self):
        return self.__vlc_widget.player.is_playing()

    def pause(self):
        # A silent output may still be opening when its first pause arrives.
        self._cancel_pause()
        def ready():
            player = self.__vlc_widget.player
            if player and player.get_state() in (vlc.State.Opening, vlc.State.Buffering,
                                                 vlc.State.NothingSpecial):
                return GLib.SOURCE_CONTINUE
            if player and player.is_playing():
                player.set_pause(1)
            self.pause_retry = None
            return GLib.SOURCE_REMOVE

        self.pause_retry = GLib.timeout_add(100, ready)

    def pause_fade(self, fade_duration_sec, fade_interval):
        cur = self.get_volume()
        target = 0
        step = (target - cur) / (fade_duration_sec / fade_interval)
        self.fade.cancel()
        self.fade.start(
            cur=cur,
            target=target,
            step=step,
            fade_interval=fade_interval,
            update_callback=self.set_volume,
            complete_callback=lambda: GLib.idle_add(self._pause_if_needed),
        )

    def _pause_if_needed(self):
        if self.__vlc_widget.player and self.get_application() is not None:
            app = self.get_application()
            if any(w is self and app.targets.get(m) == "pause" for m, w in app.windows.items()):
                self.pause()
        return GLib.SOURCE_REMOVE

    def volume_fade(self, target, fade_duration_sec, fade_interval):
        cur = self.get_volume()
        step = (target - cur) / (fade_duration_sec / fade_interval)
        self.fade.cancel()
        self.fade.start(
            cur=cur,
            target=target,
            step=step,
            fade_interval=fade_interval,
            update_callback=self.set_volume,
        )

    def media_new(self, *args):
        return self.__vlc_widget.instance.media_new(*args)

    def set_media(self, *args):
        self.__vlc_widget.player.set_media(*args)

    def set_volume(self, *args):
        self.__vlc_widget.player.audio_set_volume(*args)

    def get_volume(self):
        return self.__vlc_widget.player.audio_get_volume()

    def set_mute(self, is_mute):
        return self.__vlc_widget.player.audio_set_mute(is_mute)

    def get_position(self):
        return self.__vlc_widget.player.get_position()

    def set_position(self, *args):
        self.__vlc_widget.player.set_position(*args)

    def snapshot(self, *args):
        return self.__vlc_widget.player.video_take_snapshot(*args)

    def centercrop(self, video_width=None, video_height=None):
        # Getting dimension from libvlc is not reliable enough (need to consider timing)
        if (video_width, video_height) == (None, None):
            video_width, video_height = self.__vlc_widget.player.video_get_size()
            if video_width == 0 or video_height == 0:
                logger.warning("[CenterCrop] video_get_size is not ready yet")
                return
        logger.debug(f"[CenterCrop] Dimension {video_width}x{video_height}")
        window_ratio = self.width / self.height
        video_ratio = video_width / video_height
        if window_ratio == video_ratio:
            return
        elif video_ratio < window_ratio:
            # If window is wider than video
            # For example video ratio (4:3)=1.33..., window ratio (16:9)=1.77...
            crop_height = video_width / window_ratio
            top_offset = (video_height - crop_height) / 2
            crop_geometry = (
                f"{int(video_width)}x{int(crop_height + top_offset)}+0+{int(top_offset)}"
            )

        else:
            # If video is wider than window
            crop_width = video_height * window_ratio
            left_offset = (video_width - crop_width) / 2
            crop_geometry = (
                f"{int(crop_width + left_offset)}x{int(video_height)}+{int(left_offset)}+0"
            )

        # Crop geometry WxH+L+T: Width x Height + Left Offset + top Offset
        logger.debug(f"[CenterCrop] Crop geometry: {crop_geometry}")
        self.__vlc_widget.player.video_set_crop_geometry(crop_geometry)

    def add_audio_track(self, audio):
        self.__vlc_widget.player.add_slave(vlc.MediaSlaveType(1), audio, True)

    def _on_button_press_event(self, widget, event):
        if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 3:
            if self.menu:
                self.menu.destroy()
            self.menu = build_menu(MODE_VIDEO)
            self.menu.popup_at_pointer()
            return True
        return False

    def get_name(self):
        return self.name

    def cleanup(self):
        """Cleanup resources to prevent memory leaks"""
        self._cancel_pause()
        self.fade.cancel()
        if self.__vlc_widget:
            self.__vlc_widget.cleanup()


class VideoPlayer(BasePlayer):
    """
    <node>
    <interface name='io.github.waldachenn.izmaylovo.player'>
        <property name="mode" type="s" access="read"/>
        <property name="data_source" type="s" access="readwrite"/>
        <property name="volume" type="i" access="readwrite"/>
        <property name="is_mute" type="b" access="readwrite"/>
        <property name="is_playing" type="b" access="read"/>
        <property name="is_paused_by_user" type="b" access="readwrite"/>
        <method name='reload_config'/>
        <method name='pause_playback'/>
        <method name='start_playback'/>
        <method name='quit_player'/>
    </interface>
    </node>
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Initialize X11 threads so VLC can use hardware decoding.
        # `libX11.so.6` fix for Fedora 33
        x11 = None
        for lib in ["libX11.so", "libX11.so.6"]:
            try:
                x11 = ctypes.cdll.LoadLibrary(lib)
            except OSError:
                pass
            if x11 is not None:
                x11.XInitThreads()
                break

        self.config = None
        self.reload_config()

        # Static wallpaper (currently for GNOME only)
        if is_gnome():
            self.original_wallpaper_uri = None
            self.original_wallpaper_uri_dark = None
            if is_flatpak():
                try:
                    self.original_wallpaper_uri = subprocess.check_output(
                        "flatpak-spawn --host gsettings get org.gnome.desktop.background picture-uri",
                        shell=True,
                        encoding="UTF-8",
                    )
                    self.original_wallpaper_uri_dark = subprocess.check_output(
                        "flatpak-spawn --host gsettings get org.gnome.desktop.background picture-uri-dark",
                        shell=True,
                        encoding="UTF-8",
                    )
                except subprocess.CalledProcessError as e:
                    logger.error(f"[StaticWallpaper] {e}")
            else:
                gso = Gio.Settings.new("org.gnome.desktop.background")
                self.original_wallpaper_uri = gso.get_string("picture-uri")
                self.original_wallpaper_uri_dark = gso.get_string("picture-uri-dark")

        # Handler should be created after everything initialized
        self.active_handler, self.window_handler = None, None
        self.covered = set()
        self.targets = {}
        self.is_paused_by_user = False
        self.screen_locked = False
        self.desktop_clicks = None

    def new_window(self, gdk_monitor):
        rect = gdk_monitor.get_geometry()
        if self.mode == MODE_VIDEO:
            source = self.data_source.get(gdk_monitor.get_model()) or self.data_source["Default"]
            if workshop.is_project(source):
                try:
                    project = workshop.read_project(pathlib.Path(source).parent)
                    if project and project.web_entry:
                        return WebSceneWindow(project, self, gdk_monitor)
                except (OSError, ValueError, RecursionError, RuntimeError) as error:
                    logger.warning("Cannot read Workshop descriptor: %s", error)
                return SceneWindow(source, self)
        return PlayerWindow(
            gdk_monitor.get_model(), rect.width, rect.height,
            self.config[CONFIG_KEY_DESKTOP_FPS], application=self,
        )

    def do_activate(self):
        super().do_activate()
        self.data_source = self.config[CONFIG_KEY_DATA_SOURCE]

    def _on_monitor_removed(self, display, monitor, *args):
        self.targets.pop(monitor, None)
        self.covered.discard(monitor)
        super()._on_monitor_removed(display, monitor, *args)
        self._sync_clicks()

    def reload_config(self):
        super().reload_config()
        if hasattr(self, "targets"):
            self._apply_playback()

    def _on_active_changed(self, active):
        self.screen_locked = active
        self._apply_playback()

    def _on_window_state_changed(self, rectangles):
        geometry = {}
        for monitor in self.windows:
            rect = monitor.get_geometry()
            scale = monitor.get_scale_factor()
            geometry[monitor] = (rect.x * scale, rect.y * scale,
                                 rect.width * scale, rect.height * scale)
        self.covered = covered_monitors(geometry, rectangles)
        self._apply_playback()

    def _apply_playback(self):
        for monitor, window in self.windows.items():
            if not window:
                continue
            target = playback_target(
                monitor in self.covered, self.config[CONFIG_KEY_PAUSE_WHEN_MAXIMIZED],
                self.config[CONFIG_KEY_MUTE_WHEN_MAXIMIZED] and monitor.is_primary(),
                self.screen_locked, self.is_paused_by_user,
            )
            previous = self.targets.get(monitor)
            if previous == target:
                continue
            self.targets[monitor] = target
            logger.info("Desktop %s: %s", monitor.get_model(), target)
            if isinstance(window, (SceneWindow, WebSceneWindow)):
                window.set_paused(target == "pause")
                continue
            fade = dict(fade_duration_sec=self.config[CONFIG_KEY_FADE_DURATION_SEC],
                        fade_interval=self.config[CONFIG_KEY_FADE_INTERVAL])
            if target == "pause":
                window.pause_fade(**fade)
            elif previous in ("play", "mute"):
                window.volume_fade(0 if target == "mute" else self.volume, **fade)
            else:
                window.play_fade(0 if target == "mute" else self.volume, **fade)
        self._sync_clicks()

    def _sync_clicks(self):
        enabled = self.config[CONFIG_KEY_WEB_CLICKS]
        active = False
        for window in self.windows.values():
            if isinstance(window, WebSceneWindow) and window.view:
                window.view.set_sensitive(enabled and not window.paused)
                active |= window.view.get_sensitive()
        if active and supports_desktop_icons():
            if self.desktop_clicks is None:
                self.desktop_clicks = DesktopClicks(self._desktop_target)
        elif self.desktop_clicks is not None:
            self.desktop_clicks.close()
            self.desktop_clicks = None

    def _desktop_target(self, x, y):
        for window in self.windows.values():
            if isinstance(window, WebSceneWindow) and window.contains_point(x, y):
                return window.desktop_input
        return None

    def do_shutdown(self):
        if self.desktop_clicks is not None:
            self.desktop_clicks.close()
            self.desktop_clicks = None
        super().do_shutdown()

    @property
    def mode(self):
        return self.config[CONFIG_KEY_MODE]

    @property
    def data_source(self):
        return self.config[CONFIG_KEY_DATA_SOURCE]

    @data_source.setter
    def data_source(self, data_source):
        self.config[CONFIG_KEY_DATA_SOURCE] = data_source

        if self.mode == MODE_VIDEO:
            sizes = {}
            for monitor, window in self.windows.items():
                if isinstance(window, (SceneWindow, WebSceneWindow)):
                    continue
                source = data_source.get(monitor.get_model()) or data_source["Default"]
                if not source or workshop.is_project(source):
                    continue
                if source not in sizes:
                    try:
                        dimensions = subprocess.check_output(
                            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                             "stream=width,height", "-of", "csv=s=x:p=0", source],
                            encoding="UTF-8", timeout=10,
                        )
                        width, height = map(int, dimensions.strip().split("x"))
                        sizes[source] = (width, height)
                    except (ValueError, OSError, subprocess.SubprocessError):
                        logger.warning("Cannot probe %s", source)
                        sizes[source] = (None, None)
                media = window.media_new(source)
                """
                This loops the media itself. Using -R / --repeat and/or -L / --loop don't seem to work. However,
                based on reading, this probably only repeats 65535 times, which is still a lot of time, but might
                cause the program to stop playback if it's left on for a very long time.
                """
                media.add_option("input-repeat=65535")
                # Prevent awful ear-rape with multiple instances.
                if not monitor.is_primary():
                    media.add_option("no-audio")
                window.set_media(media)
                window.set_position(0.0)
                window.centercrop(*sizes[source])

        elif self.mode == MODE_STREAM:
            source = data_source["Default"]
            formats = get_formats(source)
            max_height = (
                max(self.windows, key=lambda m: m.get_geometry().height).get_geometry().height
            )
            video_url, video_width, video_height = get_optimal_video(formats, max_height)
            audio_url = get_best_audio(formats)

            for monitor, window in self.windows.items():
                media = window.media_new(video_url)
                media.add_option("input-repeat=65535")
                window.set_media(media)
                if monitor.is_primary():
                    window.add_audio_track(audio_url)
                else:
                    # `get_optimal_video` now might return video with audio.
                    media.add_option("no-audio")
                window.set_position(0.0)
                window.centercrop(video_width, video_height)
        else:
            raise ValueError("Invalid mode")

        self.volume = self.config[CONFIG_KEY_VOLUME]
        self.is_mute = self.config[CONFIG_KEY_MUTE]
        # Prime all new media with a frame before applying per-monitor pause.
        self.targets.clear()
        for monitor, window in self.windows.items():
            if isinstance(window, (SceneWindow, WebSceneWindow)):
                window.set_paused(False)
            else:
                window.play_fade(self.volume, self.config[CONFIG_KEY_FADE_DURATION_SEC],
                                 self.config[CONFIG_KEY_FADE_INTERVAL])
            self.targets[monitor] = "play"
        self._apply_playback()
        if self.window_handler:
            self.window_handler.schedule()

        # Everything is initialized. Create handlers if haven't (singleton pattern).
        if not self.active_handler:
            self.active_handler = ActiveHandler(self._on_active_changed)
        if not self.window_handler and not is_wayland():
            # Only create WindowHandler on X11, not Wayland
            self.window_handler = WindowHandler(self._on_window_state_changed)

        if (self.config[CONFIG_KEY_STATIC_WALLPAPER] and self.mode == MODE_VIDEO
                and not workshop.is_project(data_source["Default"])):
            self.set_static_wallpaper()
        else:
            self.set_original_wallpaper()

    @property
    def volume(self):
        return self.config[CONFIG_KEY_VOLUME]

    @volume.setter
    def volume(self, volume):
        self.config[CONFIG_KEY_VOLUME] = volume
        for monitor, window in self.windows.items():
            if monitor.is_primary() and isinstance(window, PlayerWindow):
                window.set_volume(0 if self.targets.get(monitor) == "mute" else volume)

    @property
    def is_mute(self):
        return self.config[CONFIG_KEY_MUTE]

    @is_mute.setter
    def is_mute(self, is_mute):
        self.config[CONFIG_KEY_MUTE] = is_mute
        for monitor, window in self.windows.items():
            if monitor.is_primary() and isinstance(window, PlayerWindow):
                window.set_mute(is_mute)

    @property
    def is_playing(self):
        return not self.is_paused_by_user

    def pause_playback(self):
        self.is_paused_by_user = True
        self._apply_playback()

    def start_playback(self):
        self.is_paused_by_user = False
        self._apply_playback()

    def set_static_wallpaper(self):
        # Currently for GNOME only
        if not is_gnome():
            return
        # Get the duration of the video
        try:
            duration = float(
                subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "default=noprint_wrappers=1:nokey=1",
                        self.data_source["Default"],
                    ],
                    shell=False,
                )
            )
        except subprocess.CalledProcessError:
            duration = 0
        # Find the golden ratio
        ss = time.strftime("%H:%M:%S", time.gmtime(duration / 3.14))
        # Extract the frame
        static_wallpaper_path = os.path.join(
            CONFIG_DIR, f"static-{random.randint(0, 999999):06d}.png"
        )
        ret = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                ss,
                "-i",
                self.data_source["Default"],
                "-vframes",
                "1",
                static_wallpaper_path,
            ],
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        if ret.returncode == 0 and os.path.isfile(static_wallpaper_path):
            blur_wallpaper = Image.open(static_wallpaper_path)
            blur_wallpaper = blur_wallpaper.filter(
                ImageFilter.GaussianBlur(self.config["static_wallpaper_blur_radius"])
            )
            blur_wallpaper.save(static_wallpaper_path)
            static_wallpaper_uri = pathlib.Path(static_wallpaper_path).resolve().as_uri()
            if is_flatpak():
                try:
                    subprocess.run(
                        [
                            "flatpak-spawn",
                            "--host",
                            "gsettings",
                            "set",
                            "org.gnome.desktop.background",
                            "picture-uri",
                            static_wallpaper_uri,
                        ],
                        shell=False,
                    )
                    subprocess.run(
                        [
                            "flatpak-spawn",
                            "--host",
                            "gsettings",
                            "set",
                            "org.gnome.desktop.background",
                            "picture-uri-dark",
                            static_wallpaper_uri,
                        ],
                        shell=False,
                    )
                except subprocess.CalledProcessError as e:
                    logger.error(f"[StaticWallpaper] {e}")
            else:
                gso = Gio.Settings.new("org.gnome.desktop.background")
                gso.set_string("picture-uri", static_wallpaper_uri)
                gso.set_string("picture-uri-dark", static_wallpaper_uri)

    def set_original_wallpaper(self):
        # Currently for GNOME only
        if not is_gnome():
            return
        if is_flatpak():
            try:
                if self.original_wallpaper_uri is not None:
                    subprocess.run(
                        [
                            "flatpak-spawn",
                            "--host",
                            "gsettings",
                            "set",
                            "org.gnome.desktop.background",
                            "picture-uri",
                            self.original_wallpaper_uri,
                        ],
                        shell=False,
                    )
                if self.original_wallpaper_uri_dark is not None:
                    subprocess.run(
                        [
                            "flatpak-spawn",
                            "--host",
                            "gsettings",
                            "set",
                            "org.gnome.desktop.background",
                            "picture-uri-dark",
                            self.original_wallpaper_uri,
                        ],
                        shell=False,
                    )
            except subprocess.CalledProcessError as e:
                logger.error(f"[StaticWallpaper] {e}")
        else:
            gso = Gio.Settings.new("org.gnome.desktop.background")
            gso.set_string("picture-uri", self.original_wallpaper_uri)
            gso.set_string("picture-uri-dark", self.original_wallpaper_uri_dark)
        # Purge the generated static wallpaper (and leftover if any)
        for f in glob.glob(os.path.join(CONFIG_DIR, "static-*.png")):
            os.remove(f)

    def quit_player(self):
        self.set_original_wallpaper()

        # Cleanup handlers
        if self.active_handler:
            self.active_handler.cleanup()
            self.active_handler = None

        if self.window_handler:
            self.window_handler.cleanup()
            self.window_handler = None

        # Cleanup all windows
        for _monitor, window in self.windows.items():
            if window:
                window.cleanup()

        super().quit_player()


def main(localedir="/usr/share/locale"):
    from izmaylovo.utils import init_translations
    init_translations(localedir)
    bus = SessionBus()
    app = VideoPlayer()
    try:
        bus.publish(DBUS_NAME_PLAYER, app)
    except RuntimeError as e:
        logger.error(e)
    app.run(sys.argv)


if __name__ == "__main__":
    main()
