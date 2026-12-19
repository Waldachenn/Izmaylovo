"""Per-monitor playback decisions. Rectangles are in X11 device pixels."""


def covered_monitors(monitors, windows):
    """Match only maximized/fullscreen windows to the displays they cover.

    A maximized window may exclude a panel, or have a shadow on its neighbour.
    Test each monitor's centre so that a few overlapping pixels never pause it.
    """
    return {
        monitor
        for monitor, (x, y, w, h) in monitors.items()
        if any(left <= x + w / 2 < left + width and top <= y + h / 2 < top + height
               for left, top, width, height in windows)
    }


def playback_target(covered, pause_on_cover, mute_on_cover, locked, manual_pause):
    if locked or manual_pause or (covered and pause_on_cover):
        return "pause"
    return "mute" if covered and mute_on_cover else "play"
