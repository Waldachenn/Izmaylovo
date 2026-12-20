"""Launch one silent, offscreen lock-screen source inside the app Flatpak."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys

from izmaylovo import workshop


@dataclass(frozen=True)
class WebJob:
    project: workshop.Project
    output: Path
    width: int
    height: int
    fps: int


def command(config, videos, runtime, source, name, width, height, fps):
    """Only run a selected local wallpaper, never an arbitrary web page."""
    if (config.get("lock_video") is not True or config.get("mode") != "MODE_VIDEO"
            or source not in config["data_source"].values()):
        raise ValueError("Lock wallpaper is no longer active")
    if not (2 <= width <= 1280 and 2 <= height <= 720 and 1 <= fps <= 60):
        raise ValueError("Invalid frame size or rate")
    if not re.fullmatch(r"lock-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\.rgb", name):
        raise ValueError("Invalid frame name")
    path = Path(source)
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Missing wallpaper")
    speed = config.get("playback_speed", 100)
    if type(speed) is not int or not 10 <= speed <= 200:
        speed = 100
    output = str(runtime / name)
    descriptor = workshop.is_project(path)
    if descriptor or not path.resolve().is_relative_to(Path(videos).resolve()):
        # A portal grant can cover a whole library. Only open the media
        # named in the selected project's own metadata.
        library = workshop.library_path(config, videos).resolve()
        relative = path.resolve().relative_to(library)
        if len(relative.parts) < 2:
            raise ValueError("Missing Workshop folder")
        project = workshop.read_project(library / relative.parts[0])
        if (not project or workshop.is_project(project.source) != descriptor
                or project.source.resolve() != path.resolve()):
            raise ValueError("Not the project's wallpaper")
        if project.web_entry:
            return WebJob(project, runtime / name, width, height, fps)
        if descriptor:
            assets = workshop.assets_path(config, library)
            if not assets:
                raise ValueError("Missing Wallpaper Engine assets")
            return (["izmaylovo-scene", "--window", f"0x0x{width}x{height}",
                     "--assets-dir", str(assets), "--scaling", "fill", "--silent",
                     "--noautomute", "--no-audio-processing", "--no-fullscreen-pause",
                     "--disable-mouse", "--disable-parallax", "--fps", str(fps),
                     str(project.source.parent)], {
                         "IZMAYLOVO_LOCK_FRAME": output,
                         "IZMAYLOVO_SPEED": str(speed),
                         "IZMAYLOVO_SCENE_VALUES": workshop.scene_values(config, source),
                     })
    dims = f"{width}:{height}"
    # Pace the retimed output. FFmpeg 4.4 in the bundled runtime lacks -readrate.
    rate = str(speed / 100)
    return (["ffmpeg", "-loglevel", "error", "-y", "-stdin", "-filter_threads", "1",
             "-threads", "2", "-stream_loop", "-1", "-protocol_whitelist", "file",
             "-i", str(path), "-an", "-sn", "-dn", "-vf",
             f"setpts=(PTS-STARTPTS)/{rate},fps={fps},scale={dims}:force_original_aspect_ratio=increase,crop={dims},realtime",
             "-pix_fmt", "rgb24", "-threads", "1", "-c:v", "rawvideo", "-f", "image2",
             "-update", "1", "-atomic_writing", "1", output], {})


def main():
    # Cinnamon has already scaled the target size. Set this before GDK starts.
    os.environ.update(GDK_SCALE="1", GDK_DPI_SCALE="1")
    from izmaylovo.commons import CONFIG_PATH, PROJECT, VIDEO_WALLPAPER_DIR

    try:
        source, name, width, height, fps = sys.argv[1:]
        runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / "app" / PROJECT
        config = json.loads(Path(CONFIG_PATH).read_text(encoding="utf-8"))
        job = command(config, VIDEO_WALLPAPER_DIR, runtime, source, name,
                      int(width), int(height), int(fps))
        os.umask(0o077)
        os.chdir(runtime)
        if isinstance(job, WebJob):
            from izmaylovo.player.web_lock import run
            return run(job)
        args, extra = job
        env = os.environ.copy()
        env.pop("IZMAYLOVO_XID", None)
        env.pop("IZMAYLOVO_LOCK_FRAME", None)
        env.update(extra)
        # Keep the extension's stdin and process lifetime for both backends.
        os.execve("/app/bin/" + args[0], args, env)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        print(f"Izmaylovo lock wallpaper: {error}", file=sys.stderr)
        return 1
