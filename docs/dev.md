# Development Note

Izmaylovo can be built using two methods: "Build and Install" and "Build as Flatpak."

1. **Build and Install**
   - This method requires you to have dependencies installed on your system.
   - It installs all components, including scripts, icons, and a desktop file, into a prefix (`~/.local` by default).
   - If your distro has the necessary packages, "Build and Install" is the quickest Izmaylovo setup.

2. **Build as Flatpak**
   - This method doesn't require you to have dependencies installed on your system.
   - Instead, it downloads all the dependencies and builds them into a container.
   - The initial build for Flatpak may take longer, as it needs to build all the required dependencies.

> Common dev tasks (environment setup, running, linting, building, translations, and Flatpak) are wrapped in the top-level `Makefile`. Run `make help` for the list.

## Workshop web wallpapers

The Workshop tab recognizes local `type: web` projects by their HTML entry in `project.json`. WebKitGTK 4.1 serves files through the project-local `izwall` scheme. Every resolved project directory has its own website data store. The desktop input bridge runs in a separate JavaScript world. Under Cinnamon X11 it receives pointer events from the background of Nemo's desktop.

The lock helper opens a muted offscreen web view with a disposable copy of that project's WebKit local storage. It skips the desktop input bridge and sends RGB frames to Cinnamon through the existing file protocol. The helper has no network access. The extension stays at 0.6.1.

Run the Meson tests with Node.js available to include the web scripts. With a trusted local project, change a slider, switch wallpapers and return. Check the saved value after a restart. On the lock screen check animation, hidden HTML controls and normal unlock. Verify that unlocking leaves the desktop settings intact. Buttons drawn inside a canvas may still be visible.

## Wallpaper Engine scenes on X11

The Flatpak module [scene.json](../pkgs/flatpak/scene.json) pins linux-wallpaperengine and its build dependencies. It applies [embedded.patch](../pkgs/scene/embedded.patch) and replaces the upstream root CMake file with [our scene target](../pkgs/scene/CMakeLists.txt). This builds `izmaylovo-scene` without Chromium or the upstream video player. Local Meson builds can use the same executable from `PATH`. Video projects use Izmaylovo's VLC player.

To build the helper separately, check out the commit listed in the module with recursive submodules, apply the patch with `git apply`, and copy the scene CMake file over the root `CMakeLists.txt` in that checkout. Configure with the options from the module. Build the `izmaylovo-scene` target with CMake and put it on `PATH`. Required libraries include GLFW 3.4, GLEW, GLM, SDL2, X11, PulseAudio, D-Bus, FFmpeg, FreeType and LZ4.

Each GTK desktop window passes a child X11 window ID via `IZMAYLOVO_XID`. The renderer embeds its OpenGL surface there and reads single bytes from stdin for pause (`p`), resume (`r`) and exit (`q`). It records a startup frame before honoring a pending pause. The player atomically publishes a usable frame and asks the Cinnamon background service to refresh. The service can use the project preview while the renderer starts.

### Playback and Steam folders in 0.8.0

The desktop and lock-screen scene processes receive `IZMAYLOVO_SPEED` in percent. The GLFW driver keeps wall time for frame pacing, while the scene clock scales script and shader time. Local videos use libVLC rate control and the lock-screen FFmpeg command uses setpts followed by fps and realtime for output pacing.

Steam discovery only needs the Workshop directory for app 431960 and the installed assets folder. With a Flatpak build, verify the standard paths without extra command-line grants. Also check the portal path from an existing profile and manually pasted file URIs.

A local profile may override numeric SceneScript defaults. Under `workshop_script_values`, key by absolute project.json path, then layer ID, property and parameter. For example, `{"42": {"visible": {"mode": 2}}}` is the value for a single project. Only existing numeric script parameters are changed. Delete the entry to return to the downloaded settings. The project itself stays read-only.

### Model projects in 0.7.0

For a manual build also copy `Perspective.h`, `PerspectiveRenderer.h`, `PerspectiveRenderer.cpp`, `ModelShaders.inc` and `Transforms.inc` from `pkgs/scene` into the upstream build source root. The Flatpak manifest already stages these files.

The parser selects the model renderer when a scene layer references an MDL file. The library only inspects the package index and up to 4 MiB of scene JSON for the 3D label. Larger scenes can still play. Both paths support unpacked projects. Model scenes use the same renderer for desktop and lock-screen playback.

The renderer reads rigid MDLV0023 parts and single-part MDLV0017 with vertex mask 15. It validates lengths and indices, shares meshes, loads the first material pass and diffuse texture, and sorts translucent parts. The transform graph resolves parents independently of file order. A bounded QuickJS context evaluates a subset of SceneScript and uses project defaults. Unsupported APIs can disable individual scripts. Mixed 2D layers, skeletal animation, custom shader code and camera paths are outside this renderer.

Perspective views use a camera layer, the scene camera or an estimate from scene bounds. An unrotated camera with no authored angles can track a large subject starting outside the frame. Orthographic scenes use canvas coordinates. Lighting uses up to eight sources with a shadow map for one directional light.

Run `node tests/transforms.js` and `python3 tests/model_scenes.py _build/fixtures`. Add `--renderer /path/to/izmaylovo-scene --assets "/path/to/Wallpaper Engine/assets"` to the Python command to run the offscreen motion and rejection checks under X11 with Pillow installed. Expect three rotating crystals in `prism`, a single amber crystal in `canvas` and a smaller group in `mixed` despite its unsupported mesh. The truncated mesh in `invalid` and circular parent chain in `cycle` must exit with errors. Confirm that a real project with models plays in both output modes. The Cinnamon companion remains at 0.6.1.

Use synthetic projects for tests (`tests/workshop.py`). For a manual test, use a video and a scene on separate monitors, then two scenes. Maximize a window on just one screen, check pause and resume, and switch back to local videos. Check that the renderers exit. Never put a Workshop collection or commercial `assets` in the bundle.

## Build and Install
### Dependencies
#### PyGObject
Please refer to the [official documentation](https://pygobject.readthedocs.io/en/latest/getting_started.html#gettingstarted). The system-provided PyGObject is recommended.

#### Python packages
- Installing with [uv](https://docs.astral.sh/uv/) (recommended)

  The dev environment is defined in `pyproject.toml`. Set it up, then build/install and run via the Makefile:
```bash
make sync   # uv venv --system-site-packages && uv sync
make run    # meson install into ~/.local, then run it (through the uv env)
```
  `make sync` uses `--system-site-packages` so the system-provided PyGObject (`gi`) resolves.
  `make run` installs into `~/.local` (no sudo) and runs the installed app so it loads
  its compiled resources (UI + icons) — re-run it after changing Python code. Override
  the location with `make install PREFIX=/some/prefix`.

- Installing with pip (without uv)
```bash
pip install pillow pydbus python-vlc "yt-dlp[default]" requests setproctitle
```

- Installing from system-provided packages (Fedora):
```bash
sudo dnf install python3-pillow python3-pydbus python3-requests python3-setproctitle python3-vlc yt-dlp
```

> `pyproject.toml` is the single source of truth for the Python dependencies.
> The Flatpak build derives its `pypi-deps.json` from it via `make pypi-deps`
> (which runs `pkgs/flatpak/generate-pypi-deps.sh`).

#### Linting and formatting
[Ruff](https://docs.astral.sh/ruff/) handles both linting and formatting (configured in `pyproject.toml`):
```bash
make lint     # ruff check
make format   # ruff format
```

#### Runtime dependencies
Note 1: Packages may have different names among distros. Hint: [pkgs.org](https://pkgs.org/) is very convenient to search packages for your distro.

Note 2: Please don't worry about the `gnome-desktop` package; it's just a library, not the GNOME Desktop Environment.

- Ubuntu:
```bash
sudo apt install dconf-cli libappindicator3-1 libgnome-desktop-4-1 libwebkit2gtk-4.1-0 libwnck-3-0 mesa-utils vdpauinfo xdg-user-dirs
```

- Fedora:
```bash
sudo dnf install dconf glx-utils gnome-desktop4 libappindicator-gtk3 libwnck3 vdpauinfo webkit2gtk4.1 xdg-user-dirs
```

#### Build dependencies
- Ubuntu:
```bash
sudo apt install git meson gtk-update-icon-cache desktop-file-utils
```

- Fedora:
```bash
sudo dnf install git meson gtk-update-icon-cache desktop-file-utils
```

### Install
`make install` installs into `~/.local` (no sudo). For a system-wide install, pass a prefix:
```bash
make install                      # ~/.local
sudo make install PREFIX=/usr/local
```

### Uninstall
```bash
make uninstall
```
This removes exactly what `make install` installed (from the same `PREFIX`).

## Build as Flatpak
First, please make sure you have `flatpak` and `flatpak-builder` installed on your system. For more details, please refer to the [Flatpak official documentation](https://docs.flatpak.org/en/latest/first-build.html).

All Flatpak packaging files live under [`pkgs/flatpak`](../pkgs/flatpak/), including the manifest `io.github.waldachenn.Izmaylovo.json`, the bundled build modules (`vlc.json`, `pypi-deps.json`), VLC patches (`libvlc/`), and the `shared-modules` submodule.

### Environment Setup
For Flatpak development, VSCode with the Flatpak extension (`bilelmoussaoui.flatpak-vscode`) is recommended. Alternatively, GNOME Builder is also useful when building Flatpak applications.

When cloning the Izmaylovo repo, you should also pull the submodules (`shared-modules`), as they are required for building the Flatpak.

To do so, use `--recurse-submodules` when cloning:
```bash
git clone --recurse-submodules https://github.com/Waldachenn/Izmaylovo.git
```
Alternatively, if you've already cloned the repo, use the following command:
```bash
git submodule update --init --recursive
```
### Build and Run
With the extension installed, press <kbd>F1</kbd> (command palette), search for "flatpak", and run the desired action.

![](vscode-flatpak.png)

Alternatively, build and install it from the command line (run from the repository root):
```bash
make flatpak
```

### Build a Cinnamon release

Run the following from the project root with the submodule initialized, Flathub configured and the `ostree` CLI installed. Use a fresh directory for each build. This leaves the installed development version alone.

```bash
mkdir -p _build &&
out=$(mktemp -d "$PWD/_build/release.XXXXXXXX") &&
flatpak-builder --user --install-deps-from=flathub --jobs=4 \
  --default-branch=stable --repo="$out/repo" "$out/app" \
  pkgs/flatpak/io.github.waldachenn.Izmaylovo.json &&
python3 tools/package-release.py "$out"
```

The scene renderer uses the FFmpeg headers and libraries built for VLC in `/app`. Mixing these headers with the SDK's libraries can break linking. Locale splitting is disabled so the standalone bundle contains the Russian translation.

The packaging step checks the exported app, imports the bundle into a temporary repository and validates the ZIP before writing it to the output directory. Upload the resulting `Izmaylovo-<version>-Cinnamon.zip` to the corresponding GitHub release. The other files in the build directory are for local use.

## Wallpaper Engine scene preview (0.6.0 experiment)

This standalone test opens a muted window at up to 30 FPS. It leaves the desktop,
the lock screen and the installed Izmaylovo profile unchanged. Build the player
once from the project root using the [upstream build dependencies](https://github.com/Almamu/linux-wallpaperengine#-system-requirements)
and Ninja. On Linux Mint 27 also include `libgmp-dev` for `gmpxx.h` and
`libdbus-1-dev` for D-Bus. CMake downloads Chromium Embedded Framework during configuration.

```bash
git clone https://github.com/Almamu/linux-wallpaperengine.git _build/we06/source
git -C _build/we06/source checkout --detach a0ddce586e9ff12e9d31ca6b103f6036cc1b68fe
git -C _build/we06/source submodule update --init --recursive
cmake -S _build/we06/source -B _build/we06/build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.12 -DBUILD_TESTING=OFF
cmake --build _build/we06/build --target linux-wallpaperengine --parallel 4
./tools/preview-scene.sh
```

The default scene is Izmaylovskiy Park in `Wallpaper Engine/1162017789/`.
Place the shared resources from your own installation in `Wallpaper Engine/assets/`.
Set `WE_LIBRARY` to use another collection or `WE_ASSETS` for a separate resources directory.
To preview another local scene, pass its directory as the first argument.
Close the preview window to stop playback. Git and the Flatpak build exclude
the local `Wallpaper Engine/` directory and the build tree.
