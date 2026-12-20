"""Static backgrounds for Cinnamon's per-monitor renderer and screen shield."""
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import threading

from gi.repository import GLib

from izmaylovo import workshop

log = logging.getLogger("Izmaylovo")
SCHEMA = "org.cinnamon.desktop.background"
KEYS = ("background-mode", "picture-uri-list")


def host(*args, data=None):
    cmd = ["flatpak-spawn", "--host"] if os.path.exists("/.flatpak-info") else []
    return subprocess.run(cmd + list(args), input=data, capture_output=True, text=True,
                          timeout=5, check=True).stdout.strip()


def read_settings():
    return [host("gsettings", "get", SCHEMA, key) for key in KEYS]


def apply_settings(values):
    # Commit the mode and list together. Never touch the legacy picture-uri:
    # Cinnamon interprets a write there as a request to mirror one image.
    lines = ["[/]"]
    for key, value, kind in zip(KEYS, values, ("s", "aa{sv}"), strict=True):
        parsed = GLib.Variant.parse(GLib.VariantType.new(kind), value, None, None)
        lines.append(key + "=" + parsed.print_(True))
    host("dconf", "load", "/org/cinnamon/desktop/background/", data="\n".join(lines)+"\n")


def settings_for(frames):
    entries = []
    for index, (connector, path) in enumerate(frames):
        entries.append({
            "connector": GLib.Variant("s", connector),
            "index": GLib.Variant("i", index),
            "picture-uri": GLib.Variant("s", path.as_uri()),
            "picture-options": GLib.Variant("s", "zoom"),
            "color-shading-type": GLib.Variant("s", "solid"),
            "primary-color": GLib.Variant("s", "#000000"),
            "secondary-color": GLib.Variant("s", "#000000"),
        })
    return ["'independent'", GLib.Variant("aa{sv}", entries).print_(True)]


def frame(directory, video, radius):
    from PIL import Image, ImageFilter

    path = Path(video).resolve(strict=True)
    scene = workshop.is_project(path)
    if scene:
        cached = workshop.snapshot(directory, path)
        if cached.exists():
            path = cached
        else:
            project = workshop.read_project(path.parent)
            if not project or not project.preview:
                raise ValueError(f"No preview for {path}")
            path = project.preview
    metadata = path.stat()
    key = repr((path, metadata.st_mtime_ns, metadata.st_size, radius))
    target = directory / ("frame-" + hashlib.sha256(key.encode()).hexdigest() + ".jpg")
    if target.is_file():
        return target
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        image = Path(tmp) / "still.jpg"
        if scene:
            workshop.preview_image(path).save(image, quality=95)
        else:
            # Seek just past the initial fade. Short loops may have no frame there.
            for start in ("1", "0"):
                subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y",
                                "-ss", start, "-i", str(path), "-frames:v", "1",
                                "-q:v", "2", str(image)], check=True, timeout=20)
                if image.is_file():
                    break
        if radius:
            with Image.open(image) as source:
                source.filter(ImageFilter.GaussianBlur(radius)).save(image, quality=95)
        image.replace(target)
    return target


def render(directory, monitors, sources, radius):
    frames = []
    for connector in monitors:
        video = sources.get(connector) or sources.get("Default")
        if not video:
            raise ValueError(f"No video for {connector}")
        frames.append((connector, frame(directory, video, radius)))
    return frames


class CinnamonBackground:
    """One server owns the backup across player restarts and monitor changes."""

    def __init__(self, directory):
        self.directory = Path(directory) / "backgrounds"
        self.directory.mkdir(exist_ok=True, parents=True)
        self.backup = self.directory / "previous.json"
        self.pending = None
        self.generation = 0

    def update(self, monitors, sources, radius):
        self.generation += 1
        if self.pending is not None:
            GLib.source_remove(self.pending)
            self.pending = None
        if not monitors or not sources:
            self.restore()
            return
        self.pending = GLib.timeout_add(400, self._start, self.generation,
                                        monitors, sources.copy(), radius)

    def _start(self, *args):
        self.pending = None
        threading.Thread(target=self._prepare, args=args, daemon=True).start()
        return GLib.SOURCE_REMOVE

    def _prepare(self, generation, monitors, sources, radius):
        try:
            frames = render(self.directory, monitors, sources, radius)
            GLib.idle_add(self._publish, generation, frames)
        except (OSError, ValueError, subprocess.SubprocessError):
            log.exception("Could not extract wallpaper frames")

    def _owns(self, values):
        entries = GLib.Variant.parse(GLib.VariantType.new("aa{sv}"), values[1], None, None).unpack()
        prefix = self.directory.as_uri() + "/frame-"
        return values[0] == "'independent'" and bool(entries) and all(
            item.get("picture-uri", "").startswith(prefix) for item in entries
        )

    def _publish(self, generation, frames):
        if generation != self.generation:
            return GLib.SOURCE_REMOVE
        try:
            current = read_settings()
            if not self._owns(current):
                tmp = self.backup.with_suffix(".tmp")
                tmp.write_text(json.dumps(current))
                tmp.replace(self.backup)
            target = settings_for(frames)
            if current != target:
                apply_settings(target)
            # Retain the current and previous sets while Cinnamon loads the files.
            for path in self.directory.glob("frame-*.jpg"):
                if path.as_uri() not in target[1] and path.as_uri() not in current[1]:
                    path.unlink(missing_ok=True)
        except (GLib.Error, OSError, ValueError, subprocess.SubprocessError):
            log.exception("Cannot apply Cinnamon background")
        return GLib.SOURCE_REMOVE

    def restore(self):
        if not self.backup.exists():
            return
        try:
            if self._owns(read_settings()):
                apply_settings(json.loads(self.backup.read_text()))
            self.backup.unlink()
        except (GLib.Error, OSError, ValueError, subprocess.SubprocessError):
            log.exception("Cannot restore Cinnamon background")
