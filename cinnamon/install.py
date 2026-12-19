"""Install the per-user Cinnamon companion alongside the Izmaylovo Flatpak."""
import shutil
from pathlib import Path
from gi.repository import Gio, GLib

uuid = "izmaylovo@waldachenn"
src = Path(__file__).resolve().parent / uuid
dest = Path(GLib.get_user_data_dir()) / "cinnamon" / "extensions" / uuid
dest.mkdir(parents=True, exist_ok=True)
for name in ("extension.js", "metadata.json"):
    shutil.copyfile(src / name, dest / name)
settings = Gio.Settings.new("org.cinnamon")
enabled = settings.get_strv("enabled-extensions")
if uuid not in enabled:
    if not settings.set_strv("enabled-extensions", enabled + [uuid]):
        raise RuntimeError("Unable to enable the Cinnamon extension")
    Gio.Settings.sync()
else:
    print("Reload Izmaylovo in Cinnamon Extensions to apply code updates.")
