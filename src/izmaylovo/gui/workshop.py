"""Wallpaper Engine collection tab. Use the directory portal in Flatpak."""
import logging
from pathlib import Path

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk
from PIL import Image

from izmaylovo import workshop
from izmaylovo.commons import CONFIG_DIR, VIDEO_WALLPAPER_DIR
from izmaylovo.utils import is_wayland

log = logging.getLogger("Izmaylovo")


class WorkshopTab(Gtk.Box):
    def __init__(self, panel):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.panel = panel
        self.projects = []
        self.pending = None
        self.status_monitor = None
        self.loaded = False
        header = Gtk.Box(spacing=8)
        self.library = Gtk.Button.new_from_icon_name("folder-open-symbolic", Gtk.IconSize.BUTTON)
        self.library.set_always_show_image(True)
        self.library.connect("clicked", self._choose, workshop.LIBRARY)
        self.assets = Gtk.Button()
        self.assets.connect("clicked", self._choose, workshop.ASSETS)
        self.refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.refresh.connect("clicked", self.reload)
        self.detect = Gtk.Button.new_from_icon_name("edit-find-symbolic", Gtk.IconSize.BUTTON)
        self.detect.set_always_show_image(True)
        self.detect.connect("clicked", self._paths, True)
        self.paths = Gtk.Button.new_from_icon_name("edit-paste-symbolic", Gtk.IconSize.BUTTON)
        self.paths.set_always_show_image(True)
        self.paths.connect("clicked", self._paths, False)
        for widget in (self.library, self.assets, self.detect, self.paths):
            header.pack_start(widget, False, False, 0)
        header.pack_end(self.refresh, False, False, 0)
        self.pack_start(header, False, False, 0)
        filters = Gtk.Box(spacing=8)
        self.search = Gtk.SearchEntry()
        self.search.connect("changed", self._filter)
        self.kind = Gtk.ComboBoxText()
        self.kind.connect("changed", self._filter)
        filters.pack_start(self.search, True, True, 0)
        filters.pack_start(self.kind, False, False, 0)
        self.pack_start(filters, False, False, 0)
        self.summary = Gtk.Label(xalign=0, wrap=True)
        self.pack_start(self.summary, False, False, 0)
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.view = Gtk.IconView(item_width=166, margin=6, row_spacing=8, column_spacing=6)
        self.view.set_pixbuf_column(0)
        self.view.set_text_column(1)
        self.view.set_tooltip_column(2)
        self.view.connect("button-press-event", self._press)
        self.view.connect("item-activated", lambda view, path: self._apply())
        self.view.connect("selection-changed", self._selected)
        scroll.add(self.view)
        self.pack_start(scroll, True, True, 0)
        footer = Gtk.Box(spacing=10)
        self.hint = Gtk.Label(xalign=0, wrap=True)
        self.apply = Gtk.Button(sensitive=False)
        self.apply.get_style_context().add_class("suggested-action")
        self.apply.connect("clicked", self._apply)
        footer.pack_start(self.hint, True, True, 0)
        footer.pack_end(self.apply, False, False, 0)
        self.pack_end(footer, False, False, 0)
        self.translate()
        self.connect("map", self._mapped)
        self.connect("destroy", self._cleanup)
        self.show_all()

    def translate(self):
        tr = self.panel.tr
        self.library.set_label(tr("Collection folder"))
        self.assets.set_label(tr("Shared assets"))
        self.detect.set_label(tr("Auto-detect"))
        self.detect.set_tooltip_text(tr("Find the Workshop collection and assets in standard folders"))
        self.paths.set_label(tr("Paste paths"))
        self.refresh.set_tooltip_text(tr("Reload collection"))
        self.search.set_placeholder_text(tr("Search wallpapers"))
        current = self.kind.get_active()
        self.kind.remove_all()
        for item in (tr("All wallpapers"), tr("Scenes"), tr("Videos"), tr("Web wallpapers")):
            self.kind.append_text(item)
        self.kind.set_active(max(0, current))
        self.apply.set_label(tr("Apply"))
        if self.loaded:
            self.reload()

    def _mapped(self, *_):
        if not self.loaded:
            self.reload()
        if self.status_monitor is None:
            directory = Gio.File.new_for_path(str(Path(CONFIG_DIR) / "backgrounds"))
            try:
                self.status_monitor = directory.monitor_directory(Gio.FileMonitorFlags.NONE, None)
                self.status_monitor.connect("changed", self._status_changed)
            except GLib.Error as error:
                log.warning("Scene status monitoring unavailable: %s", error)

    def _status_changed(self, monitor, file, other, event):
        if file.get_basename().endswith(".failed"):
            self._selected()

    def _cleanup(self, *_):
        if self.status_monitor is not None:
            self.status_monitor.cancel()
        if self.pending is not None:
            GLib.source_remove(self.pending)
            self.pending = None

    def _choose(self, widget, key):
        dialog = Gtk.FileChooserNative.new(widget.get_label(), self.panel.window,
                                           Gtk.FileChooserAction.SELECT_FOLDER, None, None)
        try:
            if dialog.run() == Gtk.ResponseType.ACCEPT and dialog.get_filename():
                path = workshop.folder_path(dialog.get_filename(), key)
                if path:
                    self._save_paths({key: str(path)})
                else:
                    self.panel._show_error(self._invalid_path(key))
        finally:
            dialog.destroy()

    def _invalid_path(self, key):
        tr = self.panel.tr
        if key == workshop.ASSETS:
            return tr("Choose the assets folder containing shaders and materials.")
        return tr("Select the folder containing the numbered Workshop folders.")

    def _save_paths(self, paths):
        for key, path in paths.items():
            if path:
                self.panel.config[key] = path
            else:
                self.panel.config.pop(key, None)
        self.panel._save_config()
        self.reload()

    def _paths(self, widget, automatic):
        tr = self.panel.tr
        if automatic:
            library, assets = workshop.find_folders(VIDEO_WALLPAPER_DIR)
        else:
            library = self.panel.config.get(workshop.LIBRARY)
            assets = self.panel.config.get(workshop.ASSETS)
        dialog = Gtk.Dialog(title=widget.get_label(), transient_for=self.panel.window,
                            modal=True, destroy_with_parent=True)
        dialog.add_button(tr("Cancel"), Gtk.ResponseType.CANCEL)
        apply = dialog.add_button(tr("Apply"), Gtk.ResponseType.OK)
        apply.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(16)
        box.set_spacing(8)
        entries = {}
        for key, label, value, hint in (
                (workshop.LIBRARY, tr("Collection folder"), library,
                 "…/steamapps/workshop/content/431960"),
                (workshop.ASSETS, tr("Shared assets"), assets,
                 "…/steamapps/common/wallpaper_engine/assets")):
            box.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
            entry = Gtk.Entry(width_chars=58, text=str(value or ""), placeholder_text=hint,
                              activates_default=True)
            entries[key] = entry
            box.pack_start(entry, False, False, 0)
        note = Gtk.Label(xalign=0, wrap=True, max_width_chars=62)
        if automatic and not library:
            note.set_text(tr("No collection found. Paste its path or use the folder chooser."))
        else:
            note.set_text(tr("You can paste the wallpaper_engine folder. Leave assets blank for automatic detection."))
        box.pack_start(note, False, False, 0)
        dialog.show_all()
        entries[workshop.LIBRARY].grab_focus()
        try:
            while dialog.run() == Gtk.ResponseType.OK:
                paths = {}
                for key, entry in entries.items():
                    text = entry.get_text().strip()
                    if not text and key == workshop.ASSETS:
                        paths[key] = None
                        continue
                    path = workshop.folder_path(text, key)
                    if not path:
                        note.set_text(self._invalid_path(key) + " " +
                                      tr("If Flatpak cannot access the path, select it with the folder chooser."))
                        entry.grab_focus()
                        break
                    paths[key] = str(path)
                else:
                    self._save_paths(paths)
                    break
        finally:
            dialog.destroy()

    def reload(self, *_):
        self.loaded = True
        config = self.panel.config
        library = workshop.library_path(config, VIDEO_WALLPAPER_DIR)
        self.resources = workshop.assets_path(config, library)
        self.projects = workshop.scan(library)
        self.library.set_tooltip_text(str(library))
        self.assets.set_tooltip_text(str(self.resources) if self.resources else
                                     self.panel.tr("Select the assets folder from Wallpaper Engine"))
        self._filter()

    def show_item(self, item_id):
        """Find a subscription locally before offering to run its scripts."""
        self.kind.set_active(0)
        self.search.set_text(item_id)
        self.reload()
        for row in self.view.get_model():
            project = self.projects[row[3]]
            if item_id in (project.workshop_id, project.source.parent.name):
                self.view.select_path(row.path)
                self.view.scroll_to_path(row.path, False, 0, 0)
                return True
        return False

    def _filter(self, *_):
        if not self.loaded or self.kind.get_active() == -1:
            return
        if self.pending is not None:
            GLib.source_remove(self.pending)
        tr = self.panel.tr
        scene_count = sum(p.scene for p in self.projects)
        web_count = sum(p.web_entry is not None for p in self.projects)
        text = tr("Scenes: {scenes}   ·   Videos: {videos}   ·   Web: {web}").format(
            scenes=scene_count, videos=len(self.projects) - scene_count - web_count, web=web_count)
        if not self.projects:
            text = tr("Select the folder containing the numbered Workshop folders.")
        elif scene_count and not self.resources:
            text += "   ·   " + tr("Select the assets folder from Wallpaper Engine")
        self.summary.set_text(text)
        text_query = self.search.get_text().strip()
        term = workshop.workshop_link(text_query) or text_query.casefold()
        kind = self.kind.get_active()
        model = Gtk.ListStore(GdkPixbuf.Pixbuf, str, str, int)
        self.view.set_model(model)
        placeholder = Gtk.IconTheme.get_default().load_icon("image-x-generic", 80, 0)
        for i, project in enumerate(self.projects):
            category = 1 if project.scene else (3 if project.web_entry else 2)
            if kind and kind != category:
                continue
            keywords = (project.title, project.workshop_id, project.source.parent.name)
            if term not in " ".join(keywords).casefold():
                continue
            label = tr("Scene") if project.scene else tr("Video")
            if project.web_entry:
                label = tr("Web wallpaper")
            if project.has_models:
                label = tr("3D scene")
            name = project.title if len(project.title) < 39 else project.title[:36] + "…"
            model.append([placeholder, name + "\n" + label, GLib.markup_escape_text(
                project.title + "\n" + str(project.source.parent)), i])
        self._selected()
        # Decode a single thumbnail per idle turn. Avoid starting 35 video decoders.
        self.pending = GLib.idle_add(self._thumbnail, iter(model), self.projects)

    def _thumbnail(self, rows, projects):
        row = next(rows, None)
        if row is None:
            self.pending = None
            return GLib.SOURCE_REMOVE
        image = projects[row[3]].preview
        if image:
            try:
                row[0] = workshop.preview_pixbuf(image, 160, 90)
            except (GLib.Error, OSError, ValueError, Image.DecompressionBombError) as error:
                log.warning("Preview %s: %s", image, error)
        return GLib.SOURCE_CONTINUE

    def _selection(self):
        paths = self.view.get_selected_items()
        if paths:
            return self.projects[self.view.get_model()[paths[0]][3]]
        return None

    def _selected(self, *_):
        tr = self.panel.tr
        project = self._selection()
        enabled = bool(project)
        hint = tr("Choose a wallpaper, then select a monitor.")
        if project and project.scene:
            hint = tr("Scene · silent playback · supports the live lock screen")
            if project.has_models:
                hint = tr("3D scene · experimental support for models, lighting and animation")
            status = workshop.snapshot(Path(CONFIG_DIR) / "backgrounds", project.source)
            if status.with_suffix(".failed").exists():
                hint = tr("This scene could not be rendered. A still preview is shown. Apply to retry.")
            if not self.resources:
                enabled = False
                hint = tr("Select the assets folder from Wallpaper Engine")
            elif is_wayland() or not workshop.renderer():
                enabled = False
                hint = tr("Scenes require X11 and the Izmaylovo scene renderer.")
        elif project and project.web_entry:
            hint = tr("Local web wallpaper · silent · supports the live lock screen")
            status = workshop.snapshot(Path(CONFIG_DIR) / "backgrounds", project.source)
            if status.with_suffix(".failed").exists():
                hint = tr("This scene could not be rendered. A still preview is shown. Apply to retry.")
        elif project:
            hint = tr("Video · plays with your desktop video settings")
        self.hint.set_text(hint)
        self.apply.set_sensitive(enabled)

    def _press(self, widget, event):
        if event.button != Gdk.BUTTON_SECONDARY:
            return False
        path = widget.get_path_at_pos(int(event.x), int(event.y))
        if path is not None:
            widget.select_path(path)
            self._apply()
        return True

    def _apply(self, *_):
        project = self._selection()
        if project and self.apply.get_sensitive():
            self.panel.contextMenu_monitors.show_all()
            self.panel.contextMenu_monitors.popup_at_widget(
                self.apply, Gdk.Gravity.NORTH_EAST, Gdk.Gravity.SOUTH_EAST, Gtk.get_current_event())
