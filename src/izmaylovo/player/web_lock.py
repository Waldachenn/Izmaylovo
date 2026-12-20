"""Render a Workshop page offscreen. Cinnamon receives only RGB pixels."""
import os
from pathlib import Path
import sys
import tempfile

import gi
from PIL import Image

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2

from izmaylovo.player.web_scene import create_view, entry_uri


# Keep the layout and form elements intact so scenes can restore their values.
# Hide the entire flight deck panel as well as individual buttons and settings.
LOCK_STYLE = """
* { pointer-events: none !important; cursor: none !important; }
button, input, select, textarea, [role="button"], [role="toolbar"],
#panel:has(button), #cfg:has(input), .settings:has(input), #splash {
    opacity: 0 !important;
    visibility: hidden !important;
}
"""


def publish(window, job, first):
    frame = window.get_pixbuf()
    if not frame or (frame.get_width(), frame.get_height()) != (job.width, job.height):
        raise ValueError("Invalid web frame size")
    fmt = "RGBX" if frame.get_has_alpha() else "RGB"
    image = Image.frombytes("RGB", (job.width, job.height), frame.get_pixels(),
                            "raw", fmt, frame.get_rowstride(), 1)
    # WebGL can still be compiling shaders long after the load event. Leave
    # Cinnamon's background visible instead of covering it with a solid fill.
    if first and all(low == high for low, high in image.getextrema()):
        return False
    temp = job.output.with_suffix(".rgb.tmp")
    with temp.open("xb") as stream:
        stream.write(image.tobytes())
    os.replace(temp, job.output)
    return True


def run(job):
    # A real Gtk.OffscreenWindow never takes focus or receives desktop input.
    window = Gtk.OffscreenWindow()
    window.set_default_size(job.width, job.height)
    window.set_sensitive(False)
    failed = False
    ready = False
    first = True

    def stop(*_):
        Gtk.main_quit()
        return GLib.SOURCE_REMOVE

    def fail(_view, *args):
        nonlocal failed
        failed = True
        print("Izmaylovo lock wallpaper:", args[-1], file=sys.stderr)
        stop()
        return True

    def loaded(view, event):
        nonlocal ready
        ready = event == WebKit2.LoadEvent.FINISHED

    def tick():
        nonlocal first
        if ready:
            try:
                if publish(window, job, first):
                    first = False
            except (OSError, ValueError, GLib.Error) as error:
                fail(None, error)
                return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    with tempfile.TemporaryDirectory(prefix="izmaylovo-lock-") as profile:
        view = create_view(job.project, job.fps, lock_profile=Path(profile))
        view.get_user_content_manager().add_style_sheet(WebKit2.UserStyleSheet.new(
            LOCK_STYLE, WebKit2.UserContentInjectedFrames.TOP_FRAME,
            WebKit2.UserStyleLevel.USER, None, None))
        view.connect("load-changed", loaded)
        view.connect("load-failed", fail)
        view.connect("web-process-terminated", fail)
        window.add(view)
        window.show_all()
        view.load_uri(entry_uri(job.project))
        # Cinnamon writes q on unlock or closes the pipe when it exits.
        GLib.io_add_watch(sys.stdin.fileno(), GLib.PRIORITY_DEFAULT,
                          GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, stop)
        GLib.timeout_add(round(1000 / job.fps), tick)
        try:
            Gtk.main()
        finally:
            window.destroy()
            job.output.with_suffix(".rgb.tmp").unlink(missing_ok=True)
    return int(failed)
