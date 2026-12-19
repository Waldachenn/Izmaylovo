"""Read the same kernel power supplies inside and outside the Flatpak."""
from pathlib import Path


def low_battery(threshold, root=Path("/sys/class/power_supply")):
    """Only stop playback while discharging. Never infer low charge on desktops."""
    capacities = []
    for supply in root.glob("*"):
        try:
            if (supply / "type").read_text().strip() != "Battery":
                continue
            if (supply / "scope").exists() and (supply / "scope").read_text().strip() == "Device":
                continue
            if (supply / "status").read_text().strip() == "Discharging":
                capacities.append(int((supply / "capacity").read_text()))
        except (OSError, ValueError):
            continue
    return bool(capacities) and min(capacities) <= threshold
