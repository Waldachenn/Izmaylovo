"""Read local Wallpaper Engine projects. Files named by a project stay inside it."""
import json
import logging
import struct
from dataclasses import dataclass, field
from pathlib import Path
from shutil import which
from urllib.parse import parse_qs, unquote, urlsplit

log = logging.getLogger("Izmaylovo")
LIBRARY = "workshop_directory"
ASSETS = "workshop_assets"
VIDEO_TYPES = {".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v"}
PREVIEWS = {".jpg", ".jpeg", ".gif", ".png", ".webp"}


@dataclass(frozen=True)
class Project:
    title: str
    source: Path
    preview: Path | None
    scene: bool
    workshop_id: str = ""
    has_models: bool = False
    web_entry: Path | None = None
    web_properties: dict = field(default_factory=dict, compare=False, repr=False)


def _web_properties(data):
    general = data.get("general")
    properties = general.get("properties") if isinstance(general, dict) else None
    if not isinstance(properties, dict):
        return {}
    return {
        key: {"value": spec["value"]} for key, spec in properties.items()
        if isinstance(spec, dict) and "value" in spec
        and spec.get("type") not in ("file", "directory")
        and key not in ("__proto__", "constructor", "prototype")
    }


def workshop_link(text):
    """Only treat Steam item pages as Workshop links, never use a URL as a file path."""
    try:
        url = urlsplit(text.strip())
        if (url.scheme not in ("http", "https") or url.netloc.lower() != "steamcommunity.com"
                or url.path.rstrip("/") not in ("/sharedfiles/filedetails", "/workshop/filedetails")):
            return None
        ids = parse_qs(url.query, keep_blank_values=True, max_num_fields=64).get("id", [])
    except ValueError:
        return None
    if len(ids) == 1 and ids[0].isascii() and ids[0].isdigit() and len(ids[0]) <= 20:
        return ids[0]
    return None


def _file(folder, name, suffixes):
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        return None
    root = folder.resolve()
    path = (root / name).resolve()
    if path.is_relative_to(root) and path.suffix.lower() in suffixes and path.is_file():
        return folder / path.relative_to(root)
    return None


def _contains_models(scene):
    """Classify actual layers. A package can contain unused model assets."""
    if b".mdl" not in scene.lower():
        return False
    data = json.loads(scene.decode("utf-8-sig"))
    objects = data.get("objects", []) if isinstance(data, dict) else []
    if not isinstance(objects, list):
        return False
    for layer in objects:
        if isinstance(layer, dict):
            model = layer.get("model")
            if isinstance(model, dict):
                model = model.get("value")
            if isinstance(model, str) and model.lower().endswith(".mdl"):
                return True
    return False


def _has_models(path, entry):
    # This is just a library hint. Don't unpack the textures or make a failed
    # probe prevent playback by a renderer supporting other package versions.
    limit = 4 * 1024 * 1024
    try:
        with path.open("rb") as stream:
            if path.suffix.lower() == ".json":
                return path.stat().st_size <= limit and _contains_models(stream.read(limit))
            length, version, count = struct.unpack("<I8sI", stream.read(16))
            if length != 8 or not version.startswith(b"PKGV") or count > 32768:
                return False
            target = entry.replace("\\", "/").encode("utf-8")
            location = None
            for _ in range(count):
                size, = struct.unpack("<I", stream.read(4))
                if size > 4096 or stream.tell() > limit:
                    return False
                name = stream.read(size).replace(b"\\", b"/")
                offset, size = struct.unpack("<II", stream.read(8))
                if name == target and size <= limit:
                    location = offset, size
            if location:
                stream.seek(location[0], 1)
                return _contains_models(stream.read(location[1]))
    except (OSError, ValueError, struct.error, RecursionError):
        pass
    return False


def read_project(folder):
    # Keep the document portal's public path in the profile. Its target inside
    # Flatpak (/run/flatpak/doc) is invisible to the Cinnamon extension.
    folder = Path(folder).absolute()
    meta = folder / "project.json"
    if meta.is_symlink() or not meta.is_file() or meta.stat().st_size > 4 * 1024 * 1024:
        return None
    data = json.loads(meta.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        return None
    kind = str(data.get("type", "")).lower()
    has_models = False
    web_entry = None
    if kind == "video":
        source = _file(folder, data.get("file"), VIDEO_TYPES)
    elif kind == "web":
        entry = data.get("file", "index.html")
        if not isinstance(entry, str) or "\0" in entry:
            return None
        entry = entry.replace("\\", "/")
        if ".." in Path(entry).parts or ":" in entry:
            return None
        web_entry = _file(folder, entry, {".htm", ".html"})
        if not web_entry or folder.is_symlink():
            return None
        source = meta
    elif kind == "scene":
        package = folder / "scene.pkg"
        entry = data.get("file", "scene.json")
        if (not isinstance(entry, str) or not entry.lower().endswith(".json")
                or Path(entry).is_absolute() or ".." in Path(entry).parts or "\\" in entry
                or "\0" in entry or package.is_symlink()):
            return None
        scene = package if package.is_file() else _file(folder, entry, {".json"})
        if not scene or scene == meta:
            return None
        has_models = _has_models(scene, entry)
        source = meta
    else:
        return None
    if not source:
        return None
    preview = _file(folder, data.get("preview"), PREVIEWS)
    title = " ".join(str(data.get("title") or folder.name).replace("\0", "").split())
    return Project(title[:160], source, preview, kind == "scene",
                   str(data.get("workshopid") or ""), has_models, web_entry,
                   _web_properties(data) if web_entry else {})


def steam_apps():
    for path in (".local/share/Steam", ".steam/steam",
                 ".var/app/com.valvesoftware.Steam/.local/share/Steam",
                 "snap/steam/common/.local/share/Steam"):
        yield Path.home() / path / "steamapps"


def _collection(path):
    try:
        return path.is_dir() and any((child / "project.json").is_file()
                                     for child in path.iterdir() if not child.is_symlink())
    except OSError:
        return False


def _assets(path):
    return all((path / part).is_dir() for part in ("shaders", "materials"))


def folder_path(text, key):
    """Recognize local paths copied from Nemo, Steam or the folder portal."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in ('"', "'"):
        text = text[1:-1]
    if text.startswith("file:"):
        uri = urlsplit(text)
        if uri.netloc not in ("", "localhost"):
            return None
        text = unquote(uri.path)
    if not text or "\0" in text:
        return None
    try:
        path = Path(text).expanduser()
        if not path.is_absolute():
            return None
        # Keep document portal aliases usable outside the app sandbox.
        if key == ASSETS:
            return next((p for p in (path, path / "assets", path / "common/wallpaper_engine/assets")
                         if _assets(p)), None)
        if path.name == "project.json":
            path = path.parent
        if (path / "project.json").is_file():
            path = path.parent
        return next((p for p in (path, path / "431960", path / "content/431960",
                                 path / "workshop/content/431960", path / "steamapps/workshop/content/431960")
                     if _collection(p)), None)
    except (OSError, RuntimeError, ValueError):
        return None


def find_folders(videos):
    """Prefer a populated Steam collection and resources from the same install."""
    roots = list(steam_apps())
    libraries = [p / "workshop/content/431960" for p in roots]
    libraries.append(Path(videos) / "Wallpaper Engine")
    library = next((p for p in libraries if _collection(p)), None)
    return library, assets_path({}, library)


def library_path(config, videos):
    if config.get(LIBRARY):
        return Path(config[LIBRARY])
    local = Path(videos) / "Wallpaper Engine"
    return local if _collection(local) else find_folders(videos)[0] or local


def assets_path(config, library):
    candidates = []
    if config.get(ASSETS):
        candidates.append(Path(config[ASSETS]))
    if library:
        library = Path(library)
        candidates.append(library / "assets")
        if library.parts[-3:] == ("workshop", "content", "431960"):
            candidates.append(library.parents[2] / "common/wallpaper_engine/assets")
    candidates.extend(p / "common/wallpaper_engine/assets" for p in steam_apps())
    return next((p for p in candidates if _assets(p)), None)


def scan(library):
    result = []
    try:
        children = list(Path(library).iterdir())
    except OSError:
        return result
    for folder in children:
        if folder.name.startswith(".") or folder.name == "assets" or folder.is_symlink():
            continue
        try:
            project = read_project(folder)
        except (OSError, ValueError, RuntimeError, RecursionError) as error:
            log.warning("Skipping %s: %s", folder, error)
            continue
        if project:
            result.append(project)
    return sorted(result, key=lambda p: p.title.casefold())


def is_project(source):
    """Native and web scenes store the descriptor, videos store the media file."""
    return bool(source) and Path(source).name == "project.json"


def scene_values(config, source):
    """Pass only this project's preferences to its renderer."""
    preferences = config.get("workshop_script_values", {})
    if isinstance(preferences, dict):
        values = preferences.get(str(source))
        if isinstance(values, dict):
            encoded = json.dumps(values, separators=(",", ":"))
            if len(encoded) <= 8192:
                return encoded
    return "{}"


def renderer():
    return which("izmaylovo-scene")


def preview_image(path, bounds=None):
    """Skip the black lead-in in animated Workshop thumbnails."""
    from PIL import Image

    with Image.open(path) as image:
        if image.format == "GIF" and image.is_animated:
            try:
                image.seek(3)
            except EOFError:
                image.seek(0)
        if bounds:
            image.thumbnail(bounds)
        return image.convert("RGB")


def preview_pixbuf(path, width, height):
    from gi.repository import GdkPixbuf, GLib

    if path.suffix.lower() != ".gif":
        return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), width, height, True)
    image = preview_image(path, (width, height))
    return GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(image.tobytes()), GdkPixbuf.Colorspace.RGB, False, 8,
        image.width, image.height, image.width * 3,
    )


def snapshot(directory, source):
    import hashlib

    package = Path(source).with_name("scene.pkg").resolve()
    try:
        if not package.exists():
            meta = Path(source)
            data = json.loads(meta.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                entry = _file(meta.parent, data.get("file", "scene.json"), {".json"})
                package = (entry or meta).resolve()
        version = package.stat().st_mtime_ns
    except (OSError, ValueError, RecursionError):
        version = 0
    digest = hashlib.sha256(f"{package}:{version}".encode()).hexdigest()
    return Path(directory) / ("scene-" + digest + ".jpg")
