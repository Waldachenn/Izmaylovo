[Русский](README.ru.md) · [English](README.md)

<img src="res/izmaylovo-100.png" width="100" height="100" align="right" alt="Izmaylovo">

# Izmaylovo

Live wallpapers for **Linux Mint Cinnamon on X11**. Play a different video or Wallpaper Engine scene on each monitor and keep your desktop icons in view.

When you maximize a window, Izmaylovo can pause just the wallpaper behind it. You can also set separate frame rates and battery limits for the desktop and lock screen.

## Install

[Download Izmaylovo 1.0 for x86-64](https://github.com/Waldachenn/Izmaylovo/releases/download/v1.0/Izmaylovo-1.0-Cinnamon.zip)

Extract the ZIP and open a terminal in the extracted folder. With Flatpak and Flathub set up, run

```sh
flatpak install --user --bundle ./Izmaylovo-1.0.flatpak
```

Open **Izmaylovo** from the applications menu. Click the folder icon, add a video and refresh the list. Right-click a wallpaper to choose a monitor.

**Animated lock screen (optional).** On Cinnamon 6.8, run `/usr/bin/python3 cinnamon/install.py` from the same folder, then enable live wallpapers for the lock screen in Quick Settings.

**Wallpaper Engine.** Open the Wallpaper Engine tab to find your Steam library. Scenes require the `assets` folder from your copy of Wallpaper Engine. Scene support is experimental. Some effects and 3D models may be missing.

## About

Izmaylovo is a fork of [Hidamari](https://github.com/jeffshee/hidamari) by Jeff Shee and contributors. Scene playback uses a modified [linux-wallpaperengine](https://github.com/Almamu/linux-wallpaperengine).

[Build from source](docs/dev.md) · [Report a bug](https://github.com/Waldachenn/Izmaylovo/issues) · [GPL v3](COPYING) · [Icon credits](data/icons/CREDITS.md)
