"""Create a checked Cinnamon ZIP from a completed stable Flatpak export."""

import argparse
import hashlib
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
APP = "io.github.waldachenn.Izmaylovo"
FILES = (
    "cinnamon/install.py",
    "cinnamon/README.md",
    "cinnamon/izmaylovo@waldachenn/metadata.json",
    "cinnamon/izmaylovo@waldachenn/extension.js",
    "COPYING",
    "README.md",
    "README.ru.md",
    "CHANGELOG.md",
    "ROADMAP.md",
    "docs/dev.md",
    "docs/architecture.md",
    "docs/usage.ru.md",
    "data/icons/CREDITS.md",
    "res/izmaylovo-100.png",
)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def package(directory):
    repo = directory / "repo"
    if not (repo / "config").is_file():
        raise SystemExit(f"No Flatpak export in {repo}. Complete flatpak-builder first.")
    version = re.search(r"version:\s*'([0-9.]+)'", (ROOT / "meson.build").read_text())
    if not version:
        raise SystemExit("Cannot read the release version from meson.build")
    version = version.group(1)
    name = f"Izmaylovo-{version}"
    archive = directory / f"{name}-Cinnamon.zip"
    bundle = directory / f"{name}.flatpak"
    if archive.exists() or bundle.exists():
        raise SystemExit(f"Use a fresh output directory to avoid overwriting {name}.")
    ref = f"app/{APP}/{output('flatpak', '--default-arch')}/stable"
    commit = output("ostree", f"--repo={repo}", "rev-parse", ref)
    with TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp)
        candidate = path / bundle.name
        subprocess.run(["flatpak", "build-bundle", repo, candidate, APP, "stable"], check=True)
        check = path / "check"
        ostree = ["ostree", f"--repo={check}"]
        subprocess.run([*ostree, "init", "--mode=archive-z2"], check=True)
        subprocess.run(["flatpak", "build-import-bundle", check, candidate], check=True)
        if output(*ostree, "rev-parse", ref) != commit:
            raise SystemExit("The imported Flatpak does not match the stable export.")
        launcher = output(*ostree, "cat", ref, "/files/bin/izmaylovo")
        if f"VERSION = '{version}'" not in launcher.splitlines():
            raise SystemExit(f"The exported app is not version {version}.")
        output(
            *ostree, "ls", ref, "/files/bin/izmaylovo-scene", "/files/bin/izmaylovo-lock",
            "/files/share/locale/ru/LC_MESSAGES/izmaylovo.mo",
            "/files/share/licenses/izmaylovo/CREDITS.md",
        )
        player = ROOT / "src/izmaylovo/player"
        for module in [player / "desktop_clicks.py", *player.glob("web_*.py"), *player.glob("web_*.js")]:
            installed = subprocess.check_output(
                [*ostree, "cat", ref, f"/files/share/izmaylovo/izmaylovo/player/{module.name}"]
            )
            if installed != module.read_bytes():
                raise SystemExit(f"Outdated web wallpaper module in Flatpak: {module.name}")
        for size in (32, 48, 64, 128, 256, 512):
            icon = f"icons/hicolor/{size}x{size}/apps/{APP}.png"
            installed = subprocess.check_output([*ostree, "cat", ref, f"/files/share/{icon}"])
            if installed != (ROOT / "data" / icon).read_bytes():
                raise SystemExit(f"Outdated icon in Flatpak: {icon}")
        with ZipFile(path / archive.name, "x") as zip_file:
            zip_file.write(candidate, bundle.name)
            for file in FILES:
                zip_file.write(ROOT / file, file, compress_type=ZIP_DEFLATED)
        with ZipFile(path / archive.name) as zip_file:
            if set(zip_file.namelist()) != {bundle.name, *FILES} or zip_file.testzip():
                raise SystemExit("Incomplete or corrupt release ZIP")
        candidate.rename(bundle)
        (path / archive.name).rename(archive)
    digest = hashlib.sha256()
    with archive.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    print(f"{digest.hexdigest()}  {archive}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Build directory containing repo/")
    package(parser.parse_args().directory.resolve())
