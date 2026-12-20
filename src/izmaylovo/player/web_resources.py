"""Read-only resources served to one local Workshop web project."""
from contextlib import closing
import hashlib
import mimetypes
import os
from pathlib import Path
import sqlite3
import stat
import time
from urllib.parse import quote, unquote, urlsplit

ORIGIN = "izwall://project/"
MIME_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
              ".glb": "model/gltf-binary", ".gltf": "model/gltf+json"}


def profile_key(project):
    """Keep the same profile across updates. A workshopid in JSON is untrusted."""
    root = project.source.parent.resolve()
    return hashlib.sha256(os.fsencode(root)).hexdigest()


def copy_local_storage(profile, destination):
    """Snapshot only our WebKit origin, including committed WAL changes."""
    relative = Path("localstorage/izwall_project_0.localstorage")
    source = profile / relative
    if not source.is_file():
        return
    target = destination / relative
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    deadline = time.monotonic() + 2

    def check_time(*_):
        if time.monotonic() > deadline:
            raise TimeoutError("Wallpaper storage busy")

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        with closing(sqlite3.connect(target)) as snapshot:
            db.backup(snapshot, pages=128, progress=check_time, sleep=0.05)


def entry_uri(project):
    return ORIGIN + quote(project.web_entry.relative_to(project.source.parent).as_posix())


def open_resource(root, uri):
    """Walk relative to the project, even if a Steam update swaps out a symlink."""
    url = urlsplit(uri)
    if url.scheme != "izwall" or url.netloc != "project" or not url.path.startswith("/"):
        raise ValueError("Invalid resource origin")
    parts = unquote(url.path[1:], errors="strict").split("/")
    if any(part in ("", ".", "..") or "\\" in part or "\0" in part for part in parts):
        raise ValueError("Invalid resource path")
    suffix = Path(parts[-1]).suffix.lower()
    mime = MIME_TYPES.get(suffix) or mimetypes.guess_type(parts[-1])[0] or "application/octet-stream"
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Not a regular resource")
        return fd, info.st_size, mime
    except Exception:
        os.close(fd)
        raise
