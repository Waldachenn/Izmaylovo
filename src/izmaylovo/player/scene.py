"""One independently controlled, non-focusable X11 renderer per desktop."""
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import time

from gi.repository import Gdk, GLib, Gtk
from PIL import Image, ImageStat
from pydbus import SessionBus

from izmaylovo import workshop
from izmaylovo.commons import CONFIG_DIR, CONFIG_KEY_DESKTOP_FPS, CONFIG_KEY_SPEED, DBUS_NAME_SERVER
from izmaylovo.utils import is_wayland

log = logging.getLogger("Izmaylovo")


class SceneWindow(Gtk.ApplicationWindow):
    def __init__(self, source, application):
        super().__init__(application=application, accept_focus=False)
        self.source = Path(source)
        self.frame = workshop.snapshot(Path(CONFIG_DIR) / "backgrounds", source)
        self.child = self.watch = self.tmp = None
        self.paused = False
        self.picture = None
        self.area = Gtk.DrawingArea()
        self.add(self.area)
        self.area.connect("draw", self._draw)
        self.area.show()
        self.connect("destroy", lambda *_: self.cleanup())
        self.connect("map", self._start)

    def _draw(self, widget, cr):
        if not self.picture:
            return False
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        iw, ih = self.picture.get_width(), self.picture.get_height()
        scale = max(w / iw, h / ih)
        cr.translate((w - iw * scale) / 2, (h - ih * scale) / 2)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_pixbuf(cr, self.picture, 0, 0)
        cr.paint()
        return True

    def _start(self, *_):
        if self.child:
            return
        try:
            project = workshop.read_project(self.source.parent)
            if not project or not project.scene:
                raise ValueError("Invalid scene")
            preview = self.frame if self.frame.exists() else project.preview
            if preview:
                try:
                    self.picture = workshop.preview_pixbuf(preview, 1920, 1080)
                except (GLib.Error, OSError, ValueError, Image.DecompressionBombError) as error:
                    log.warning("Scene preview unavailable: %s", error)
            config = self.get_application().config
            engine = workshop.renderer()
            assets = workshop.assets_path(config, self.source.parent.parent)
            if not assets or not engine or is_wayland():
                raise ValueError("Missing shared assets, renderer or X11")
            self.frame.parent.mkdir(exist_ok=True, parents=True)
            self.tmp = tempfile.TemporaryDirectory(dir=self.frame.parent)
            self.capture = Path(self.tmp.name) / "startup.jpg"
            window = self.area.get_window()
            window.get_display().sync()
            self.child = subprocess.Popen(
                [engine, "--assets-dir", str(assets), "--scaling", "fill", "--silent",
                 "--noautomute", "--no-audio-processing", "--no-fullscreen-pause",
                 "--fps", str(config[CONFIG_KEY_DESKTOP_FPS]), "--screenshot", str(self.capture),
                 str(self.source.parent)],
                cwd=self.tmp.name,
                env=dict(os.environ, IZMAYLOVO_XID=str(window.get_xid()),
                         IZMAYLOVO_SPEED=str(config[CONFIG_KEY_SPEED]),
                         IZMAYLOVO_SCENE_VALUES=workshop.scene_values(config, self.source)),
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            )
            self.deadline = time.monotonic() + 25
            self.watch = GLib.timeout_add(250, self._watch)
            log.info("Started scene %s in X11 window %s", project.title, window.get_xid())
            if self.paused:
                self._send(b"p")
        except (ValueError, RuntimeError, OSError) as exc:
            self._failed(str(exc))

    def _watch(self):
        if self.child.poll() is not None:
            self.watch = None
            self._failed("Renderer exited")
            return GLib.SOURCE_REMOVE
        if self.capture is not None:
            if time.monotonic() > self.deadline:
                self.watch = None
                self._failed("No usable frame from renderer")
                return GLib.SOURCE_REMOVE
            if self.capture.exists():
                try:
                    with Image.open(self.capture) as image:
                        image.load()
                        if ImageStat.Stat(image.convert("L")).stddev[0] < 1:
                            return GLib.SOURCE_CONTINUE
                    self.capture.replace(self.frame)
                    self.capture = None
                    self.frame.with_suffix(".failed").unlink(missing_ok=True)
                    SessionBus().get(DBUS_NAME_SERVER).scene_ready()
                except OSError:
                    pass  # The renderer may still be writing the first frame.
                except GLib.Error as error:
                    log.warning("Could not notify background service: %s", error)
        return GLib.SOURCE_CONTINUE

    def _failed(self, reason):
        log.warning("Using still image for %s: %s", self.source, reason)
        self.cleanup()
        self.area.queue_draw()
        try:
            self.frame.parent.mkdir(exist_ok=True, parents=True)
            self.frame.with_suffix(".failed").write_text(reason)
        except OSError:
            log.exception("Could not save scene status")

    def _send(self, command):
        if self.child and self.child.poll() is None:
            try:
                self.child.stdin.write(command)
                self.child.stdin.flush()
            except BrokenPipeError:
                pass

    def set_paused(self, paused):
        if self.paused != paused:
            self.paused = paused
            self._send(b"p" if paused else b"r")

    def cleanup(self):
        if self.watch is not None:
            GLib.source_remove(self.watch)
            self.watch = None
        if self.child:
            self._send(b"q")
            try:
                self.child.wait(timeout=0.6)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
            try:
                self.child.stdin.close()
            except BrokenPipeError:
                pass
            self.child = None
        if self.tmp:
            self.tmp.cleanup()
            self.tmp = None
