"""Per-monitor Workshop web wallpapers, separate from ordinary browser pages."""
import json
import logging
from pathlib import Path
import sqlite3
from weakref import WeakValueDictionary

import gi

gi.require_version("WebKit2", "4.1")
from gi.repository import Gio, GLib, Gtk, WebKit2

from izmaylovo import workshop
from izmaylovo.commons import CONFIG_DIR, CONFIG_KEY_DESKTOP_FPS, CONFIG_KEY_WEB_CLICKS
from izmaylovo.player.web_player import setup_render_device
from izmaylovo.player.web_resources import copy_local_storage, entry_uri, open_resource, profile_key

log = logging.getLogger("Izmaylovo")
INPUT_WORLD = "izmaylovo-desktop-input"
POLICY = (
    "default-src 'none'; script-src izwall: 'unsafe-inline' 'wasm-unsafe-eval'; "
    "style-src izwall: 'unsafe-inline'; img-src izwall: data: blob:; "
    "font-src izwall: data:; media-src izwall: data: blob:; connect-src izwall:; "
    "worker-src izwall: blob:; base-uri 'none'; form-action 'none'; frame-src 'none'"
)


def serve(request, root):
    try:
        fd, size, mime = open_resource(root, request.get_uri())
        stream = Gio.UnixInputStream.new(fd, True)
        request.finish(stream, size, mime)
    except (OSError, ValueError):
        request.finish_error(GLib.Error.new_literal(
            Gio.io_error_quark(), "Unavailable wallpaper resource", Gio.IOErrorEnum.NOT_FOUND))


def allow_navigation(view, decision, kind, entry):
    if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
        uri = decision.get_navigation_action().get_request().get_uri()
        if uri.split("#", 1)[0] == entry:
            return False
    elif kind == WebKit2.PolicyDecisionType.RESPONSE:
        return False
    decision.ignore()
    return True


# All projects use the same local URI scheme. Never share a data manager
# across project directories, even if they declare the same Workshop ID.
_contexts = WeakValueDictionary()


def project_context(project, lock_profile=None):
    key = profile_key(project)
    if lock_profile is None and (context := _contexts.get(key)):
        return context
    data = Path(GLib.get_user_data_dir()) / "izmaylovo" / "web-wallpapers" / key
    cache = Path(GLib.get_user_cache_dir()) / "izmaylovo" / "web-wallpapers" / key
    try:
        if lock_profile is not None:
            # Scenes can autosave even without user input. Give each lock
            # renderer its own disposable store, never the desktop context.
            copy_local_storage(data, lock_profile / "data")
            data, cache = lock_profile / "data", lock_profile / "cache"
        for directory in (data, cache):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        store = WebKit2.WebsiteDataManager(base_data_directory=str(data),
                                           base_cache_directory=str(cache))
        context = WebKit2.WebContext.new_with_website_data_manager(store)
    except (OSError, GLib.Error, sqlite3.Error) as error:
        if lock_profile is not None:
            raise RuntimeError("Cannot load wallpaper settings") from error
        log.warning("Cannot persist web wallpaper settings: %s", error)
        context = WebKit2.WebContext.new_ephemeral()
    context.register_uri_scheme("izwall", serve, project.source.parent)
    manager = context.get_security_manager()
    manager.register_uri_scheme_as_cors_enabled("izwall")
    manager.register_uri_scheme_as_secure("izwall")
    context.connect("download-started", lambda _, download: download.cancel())
    if lock_profile is None:
        _contexts[key] = context
    return context


def create_view(project, fps, *, lock_profile=None):
    setup_render_device()
    context = project_context(project, lock_profile)
    view = WebKit2.WebView(web_context=context, default_content_security_policy=POLICY)
    # Keep the Python wrapper alive for other monitors using this project.
    view.project_context = context
    settings = view.get_settings()
    settings.set_enable_webgl(True)
    settings.set_enable_webrtc(False)
    settings.set_enable_media_stream(False)
    settings.set_enable_fullscreen(False)
    settings.set_allow_file_access_from_file_urls(False)
    settings.set_allow_universal_access_from_file_urls(False)
    view.set_is_muted(True)
    view.set_can_focus(False)
    view.connect("decide-policy", allow_navigation, entry_uri(project))
    view.connect("permission-request", lambda _, request: request.deny() or True)
    view.connect("run-file-chooser", lambda _, request: request.cancel() or True)
    view.connect("context-menu", lambda *_: True)
    view.connect("script-dialog", lambda *_: True)
    properties = json.dumps(project.web_properties, allow_nan=False)
    bridge = Path(__file__).with_name("web_scene.js").read_text(encoding="utf-8")
    script = f"({bridge})({properties}, {fps});"
    view.get_user_content_manager().add_script(WebKit2.UserScript.new(
        script, WebKit2.UserContentInjectedFrames.TOP_FRAME,
        WebKit2.UserScriptInjectionTime.START, None, None))
    # Isolate the hit tests from Workshop code. Only an actual range control
    # receives drag updates. The page cannot replace the input dispatcher.
    scripts = ["web_preferences.js"]
    if lock_profile is None:
        scripts.insert(0, "web_input.js")
    for filename in scripts:
        controls = Path(__file__).with_name(filename).read_text(encoding="utf-8")
        view.get_user_content_manager().add_script(WebKit2.UserScript.new_for_world(
            controls, WebKit2.UserContentInjectedFrames.TOP_FRAME,
            WebKit2.UserScriptInjectionTime.START, INPUT_WORLD, None, None))
    return view


class WebSceneWindow(Gtk.ApplicationWindow):
    def __init__(self, project, application, monitor):
        super().__init__(application=application, accept_focus=False)
        self.paused = False
        self.monitor = monitor
        self.area_handler = None
        self.view = None
        self.project = project
        frame = workshop.snapshot(Path(CONFIG_DIR) / "backgrounds", project.source)
        self.status = frame.with_suffix(".failed")
        self.connect("destroy", lambda *_: self.cleanup())
        try:
            self.view = create_view(project, application.config[CONFIG_KEY_DESKTOP_FPS])
            self.add(self.view)
            self.view.set_sensitive(application.config[CONFIG_KEY_WEB_CLICKS])
            self.area_handler = monitor.connect("notify::workarea", self._fit)
            self._fit()
            self.view.connect("load-changed", self._loaded)
            self.view.connect("load-failed", self._failed)
            self.view.connect("web-process-terminated", self._failed)
            self.view.show()
            self.view.load_uri(entry_uri(project))
        except (ValueError, OSError, GLib.Error, RuntimeError, TypeError) as error:
            self._failed(None, error)

    def _fit(self, *_):
        # Keep edge controls clear of panels, including vertical Cinnamon panels.
        full = self.monitor.get_geometry()
        area = self.monitor.get_workarea()
        left, top = area.x - full.x, area.y - full.y
        self.view.set_margin_left(max(0, left))
        self.view.set_margin_top(max(0, top))
        self.view.set_margin_right(max(0, full.width - left - area.width))
        self.view.set_margin_bottom(max(0, full.height - top - area.height))

    def _local_point(self, root_x, root_y):
        _, origin_x, origin_y = self.get_window().get_origin()
        offset_x, offset_y = self.view.translate_coordinates(self, 0, 0)
        scale = self.get_scale_factor()
        return (root_x // scale - origin_x - offset_x,
                root_y // scale - origin_y - offset_y)

    def contains_point(self, root_x, root_y):
        if (self.paused or not self.view or not self.view.get_mapped()
                or not self.view.get_sensitive()):
            return False
        x, y = self._local_point(root_x, root_y)
        return (0 <= x < self.view.get_allocated_width()
                and 0 <= y < self.view.get_allocated_height())

    def desktop_input(self, phase, root_x, root_y):
        if not self.view or not self.view.get_mapped():
            return
        if phase != "cancel" and (self.paused or not self.view.get_sensitive()):
            return
        x, y = self._local_point(root_x, root_y)
        args = json.dumps([phase, x, y])
        self.view.evaluate_javascript(
            f"window.izmaylovoInput?.(...{args})", -1, INPUT_WORLD, None, None, None, None)

    def _loaded(self, view, event):
        if self.view and event == WebKit2.LoadEvent.FINISHED:
            try:
                self.status.unlink(missing_ok=True)
            except OSError:
                log.warning("Cannot clear web scene status")
            self.set_paused(self.paused)

    def set_paused(self, paused):
        self.paused = paused
        if self.view:
            if paused:
                self.desktop_input("cancel", 0, 0)
            js = f"window.izmaylovoPause?.({json.dumps(paused)})"
            self.view.evaluate_javascript(js, -1, None, None, None, None, None)

    def _failed(self, view, *args):
        if view and view is not self.view:
            return True
        log.warning("Cannot render web wallpaper %s: %s", self.project.title, args[-1])
        self.cleanup()
        try:
            self.status.parent.mkdir(exist_ok=True, parents=True)
            self.status.write_text("Web scene failed")
            if self.project.preview:
                image = Gtk.Image.new_from_pixbuf(workshop.preview_pixbuf(self.project.preview, 1280, 720))
                self.add(image)
                image.show()
        except (GLib.Error, OSError, ValueError):
            log.warning("Could not display the wallpaper preview")
        return True

    def cleanup(self):
        if self.area_handler is not None:
            self.monitor.disconnect(self.area_handler)
            self.area_handler = None
        if self.view:
            view, self.view = self.view, None
            view.destroy()
