"""Generate small stand-alone Workshop test projects without commercial assets."""
import argparse
import json
import math
import os
from pathlib import Path
from struct import pack
import subprocess
import tempfile
import time


def encode(data):
    return json.dumps(data).encode()


def package(files):
    header = bytearray(pack("<I8sI", 8, b"PKGV0024", len(files)))
    payload = bytearray()
    for name, data in files.items():
        name = name.encode()
        header.extend(pack("<I", len(name)) + name + pack("<II", len(payload), len(data)))
        payload.extend(data)
    return header + payload


def mesh(material, triangles, wide):
    # Duplicate vertices so each facet has a constant unit normal.
    vertices = []
    for a, b, c in triangles:
        u = [j - i for i, j in zip(a, b)]
        v = [j - i for i, j in zip(a, c)]
        n = [u[i-2]*v[i-1] - u[i-1]*v[i-2] for i in range(3)]
        normal = [k / math.hypot(*n) for k in n]
        vertices.extend((*p, *normal, 1, 0, 0, 1, 0, 0) for p in (a, b, c))
    xyz = list(zip(*vertices))[:3]
    bounds = [fn(axis) for fn in (min, max) for axis in xyz]
    indices = pack("<" + ("I" if wide else "H") * len(vertices), *range(len(vertices)))
    return (material.encode() + b"\0" + pack("<I6fII", wide, *bounds, 15, len(vertices)*48)
            + b"".join(pack("<12f", *vertex) for vertex in vertices)
            + pack("<I", len(indices)) + indices)


def crystal(files, legacy=False):
    path = "models/facet.mdl" if legacy else "models/gem.mdl"
    colors = ["1 0.39 0.08"] if legacy else ["0.12 0.88 1", "0.23 0.42 1", "0.63 0.32 1"]
    data = bytearray(pack("<9sIII", b"MDLV0017" if legacy else b"MDLV0023", 15, 1, len(colors)))
    ring = [(math.sin(i*math.pi/3), .25, math.cos(i*math.pi/3)) for i in range(6)]
    for i, color in enumerate(colors):
        material = f"materials/{Path(path).stem}-{i}.json"
        files[material] = encode({"passes": [{"shader": "generic4",
                                 "constantshadervalues": {"color": color, "roughness": .27}}]})
        faces = []
        for j in range(i, 6, len(colors)):
            a, b = ring[j], ring[(j+1) % 6]
            faces.extend([((0, 1.3, 0), a, b), ((0, -1.5, 0), b, a)])
        data.extend(mesh(material, faces, i == 1))
        data.extend(bytes(1 if legacy else 6))
    files[path] = bytes(data) + (b"" if legacy else b"\0")
    return path


def project(folder, kind):
    files = {}
    gem = crystal(files)
    amber = crystal(files, legacy=True)
    spin = {"value": "0 0 0", "script": """
        export function update(value) {
            value.y = engine.runtime * 64;
            value.z = 12 * Math.sin(engine.runtime);
            return value;
        }"""}
    general = {"orthogonalprojection": None, "ambientcolor": "0.17 0.22 0.32",
               "clearcolor": "0.035 0.06 0.16", "fov": 42}
    camera = {"eye": "0 1 5", "center": "0 0 0", "up": "0 1 0"}
    objects = [
        {"id": 8, "model": gem, "parent": 42},
        {"id": 9, "model": amber, "parent": 42, "origin": "1.85 0 0", "scale": .34},
        {"id": 4, "model": amber, "parent": 42, "origin": "-1.85 0 0", "scale": .34},
        {"id": 42, "angles": spin},
        {"id": 7, "light": "lpoint", "origin": "-2 3 4", "intensity": 4, "radius": 13},
    ]
    if kind == "canvas":
        general["orthogonalprojection"] = {"width": 640, "height": 360}
        objects = [{"id": 6, "model": amber, "angles": spin, "scale": 88, "origin": "320 180 0"},
                   {"id": 7, "light": "ldirectional", "angles": "0 0.8 -0.5", "intensity": 2}]
    elif kind == "mixed":
        camera = {}
        files["models/bad.mdl"] = b"MDLV0099\0"
        objects += [{"id": 12, "model": "models/bad.mdl"}]
    elif kind == "invalid":
        files[gem] = files[gem][:64]
        objects = [{"id": 1, "model": gem}]
    elif kind == "cycle":
        objects[3]["parent"] = 8
    elif kind != "prism":
        raise ValueError(kind)
    files["scene.json"] = encode({"camera": camera, "general": general, "objects": objects})
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "project.json").write_bytes(encode({"title": kind, "type": "scene",
                                                 "file": "scene.json", "general": {"properties": {}}}))
    (folder / "scene.pkg").write_bytes(package(files))


def verify(folder, renderer, assets):
    """Exercise the actual offscreen renderer. Requires X11 and OpenGL."""
    from PIL import Image, ImageStat
    with tempfile.TemporaryDirectory() as work:
        frame = Path(work) / "frame.rgb"
        cmd = [renderer, "--window", "0x0x640x360", "--assets-dir", assets,
               "--scaling", "fill", "--silent", "--noautomute", "--no-audio-processing",
               "--no-fullscreen-pause", "--disable-mouse", "--disable-parallax",
               "--fps", "15", folder.resolve()]
        env = dict(os.environ, IZMAYLOVO_LOCK_FRAME=str(frame))
        env.pop("IZMAYLOVO_XID", None)
        with subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.PIPE) as proc:
            try:
                timeout = time.monotonic() + 15
                while not frame.exists() and proc.poll() is None and time.monotonic() < timeout:
                    time.sleep(.04)
                if folder.name in ("invalid", "cycle"):
                    assert not frame.exists() and proc.poll() == 1, (folder, proc.poll())
                    return
                assert frame.is_file() and proc.poll() is None, (folder, proc.poll())
                first = frame.read_bytes()
                time.sleep(1.2)
                second = frame.read_bytes()
                assert first != second and proc.poll() is None, folder
                image = Image.frombytes("RGB", (640, 360), second)
                assert ImageStat.Stat(image.convert("L")).stddev[0] > 2, folder
            finally:
                if proc.poll() is None:
                    try:
                        proc.communicate(b"q\n", timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--renderer", type=Path)
    parser.add_argument("--assets", type=Path)
    args = parser.parse_args()
    if bool(args.renderer) != bool(args.assets):
        parser.error("--renderer and --assets must be specified together")
    for kind in ("prism", "canvas", "mixed", "invalid", "cycle"):
        project(args.destination / kind, kind)
        if args.renderer:
            verify(args.destination / kind, args.renderer.resolve(), args.assets.resolve())
            print(kind, "OK")
