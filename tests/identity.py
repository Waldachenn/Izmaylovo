"""Check app identity without importing GTK or touching a live session."""
import configparser
import json
from pathlib import Path
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1]
app = "io.github.waldachenn.Izmaylovo"
manifest = json.loads((root / f"pkgs/flatpak/{app}.json").read_text())
assert manifest["app-id"] == app
assert "--filesystem=xdg-videos/Izmaylovo:create" in manifest["finish-args"]
desktop = configparser.ConfigParser()
desktop.read(root / f"data/{app}.desktop.in")
entry = desktop["Desktop Entry"]
assert entry["Exec"] == manifest["command"] == "izmaylovo"
assert entry["Icon"] == app and entry["Name"] == "Izmaylovo"
ui = ET.parse(root / "src/izmaylovo/assets/control.ui")
assert ui.findtext(".//property[@name='logo-icon-name']") == app
for path in (root / "src/izmaylovo").rglob("*.py"):
    assert "io.github.jeffshee." not in path.read_text(), path
for size in (32, 48, 64, 128, 256, 512):
    assert (root / f"data/icons/hicolor/{size}x{size}/apps/{app}.png").is_file()
