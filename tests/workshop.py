"""Small synthetic fixtures keep Workshop content out of the source tree."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from model_scenes import encode, package, project as model_project

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from izmaylovo import workshop as we
from izmaylovo.background import frame
from izmaylovo.player.web_resources import entry_uri, open_resource, profile_key


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = self.root / "Wallpaper Engine"
        self.library.mkdir()

    def add(self, name, kind, filename, title):
        folder = self.library / name
        folder.mkdir()
        (folder / "project.json").write_text(json.dumps({
            "title": title, "type": kind, "file": filename, "preview": "preview.jpg",
        }), encoding="utf-8-sig")
        return folder

    def test_collection(self):
        scene = self.add("35", "Scene", "scene.json", "Парк")
        (scene / "scene.pkg").touch()
        video = self.add("12", "video", "clip.MP4", "Snow")
        (video / "clip.MP4").touch()
        self.add("14", "web", "index.html", "Web")
        self.add("16", "scene", "scene.json", "Incomplete")
        (self.add("19", "video", "missing", "") / "project.json").write_text("{")
        projects = we.scan(self.library)
        self.assertEqual([p.source for p in projects], [video / "clip.MP4", scene / "project.json"])
        self.assertEqual([we.is_project(p.source) for p in projects], [False, True])
        self.assertEqual(projects[1].title, "Парк")

    def test_external_files_rejected(self):
        outside = self.library / "outside.mp4"
        outside.touch()
        self.add("1", "video", "../outside.mp4", "")
        self.add("2", "video", str(outside), "")
        folder = self.add("3", "video", "link.mp4", "")
        (folder / "link.mp4").symlink_to(outside)
        self.assertEqual(we.scan(self.library), [])

    def test_web_project(self):
        project = self.add("73", "Web", "site/index 1.HTML", "Clouds")
        (project / "site").mkdir()
        (project / "site/index 1.HTML").write_text("<html></html>")
        meta = project / "project.json"
        data = json.loads(meta.read_bytes())
        data["general"] = {"properties": {
            "wind": {"type": "slider", "value": 20}, "bad": None,
            "local": {"type": "file", "value": "/home/file"},
        }}
        meta.write_text(json.dumps(data))
        web, = we.scan(self.library)
        self.assertFalse(web.scene)
        self.assertEqual(web.source, meta)
        self.assertEqual(entry_uri(web), "izwall://project/site/index%201.HTML")
        self.assertEqual(web.web_properties, {"wind": {"value": 20}})
        Image.new("RGB", (40, 30), "red").save(project / "preview.jpg")
        with patch("izmaylovo.background.subprocess.run") as ffmpeg:
            self.assertTrue(frame(self.root, meta, 0).is_file())
            ffmpeg.assert_not_called()

    def test_profiles_are_per_project_and_survive_updates(self):
        projects = []
        for folder in ("a", "b"):
            directory = self.add(folder, "web", "index.html", "Same name")
            (directory / "index.html").touch()
            meta = directory / "project.json"
            meta.write_text(json.dumps({**json.loads(meta.read_bytes()), "workshopid": "123"}))
            projects.append(we.read_project(directory))
        first, second = map(profile_key, projects)
        self.assertNotEqual(first, second)
        self.assertRegex(first, "^[a-f0-9]{64}$")
        projects[0].web_entry.write_text("updated")
        projects[0].source.write_text('{"title":"Updated","type":"web","file":"index.html"}')
        self.assertEqual(profile_key(we.read_project(self.library / "a")), first)

    def test_invalid_web_entries(self):
        for i, bad in enumerate(("../other.html", "/other.html", "https://example.org",
                                 "missing.html", "run.exe", "data:abc.html", "bad\0.html")):
            folder = self.add(str(i), "web", bad, "invalid")
            (folder / "run.exe").touch()
        self.assertEqual(we.scan(self.library), [])

    def test_local_resources(self):
        project = self.add("web", "web", "index.html", "Clouds")
        (project / "js").mkdir()
        (project / "js/clouds.js").write_bytes(b"test")
        (project / "redirect").symlink_to(self.root, target_is_directory=True)
        (project / "outside").symlink_to(self.root / "private")
        (self.root / "private").touch()
        fd, size, mime = open_resource(project, "izwall://project/js/clouds.js?v=3")
        with os.fdopen(fd, "rb") as stream:
            self.assertEqual(stream.read(), b"test")
        self.assertEqual((size, mime), (4, "text/javascript"))
        for name in ("%2e%2e/%2e%2e/private", "js/../project.json", "outside",
                     "redirect/private", "%2fetc/passwd", "js", "a%00b", "js%5Cclouds.js"):
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                open_resource(project, "izwall://project/" + name)
        for uri in ("file:///etc/passwd", "izwall://other/project.json", "https://example.org/"):
            with self.assertRaises(ValueError):
                open_resource(project, uri)

    def test_workshop_links(self):
        url = "https://steamcommunity.com/sharedfiles/filedetails/?id=3811917786"
        self.assertEqual(we.workshop_link(url + "&l=russian"), "3811917786")
        self.assertEqual(we.workshop_link(url.replace("sharedfiles", "workshop")), "3811917786")
        for wrong in (url + "&id=99", url + "../", url.replace(".com", ".com.evil"),
                      "file:///sharedfiles/filedetails/?id=1", "https://steamcommunity.com/",
                      "https://steamcommunity.com/sharedfiles/filedetails/?id="):
            self.assertIsNone(we.workshop_link(wrong))

    def test_workshop_id_is_independent_of_directory_name(self):
        scene = self.add("renamed", "Scene", "scene.json", "Saturn")
        (scene / "scene.pkg").touch()
        meta = scene / "project.json"
        data = json.loads(meta.read_text(encoding="utf-8-sig"))
        data["workshopid"] = "3589454154"
        meta.write_text(json.dumps(data))
        self.assertEqual(we.read_project(scene).workshop_id, "3589454154")
        self.assertFalse(we.read_project(scene).has_models)

    def test_models_detected_without_workshop_id(self):
        for kind in ("prism", "canvas", "mixed"):
            folder = self.library / kind
            model_project(folder, kind)
            scene = we.read_project(folder)
            self.assertEqual(scene.workshop_id, "")
            self.assertTrue(scene.has_models)

    def test_unused_mesh_and_invalid_package_are_not_model_scenes(self):
        scene = self.add("20", "scene", "scene.json", "Park")
        archive = scene / "scene.pkg"
        for contents in (package({"models/unused.mdl": b"", "scene.json": encode({
                "objects": [{"model": "", "image": "unused.mdl"}]})}),
                b"\x08\0\0\0PKGV0024" + bytes([255])*4, b""):
            archive.write_bytes(contents)
            self.assertFalse(we.read_project(scene).has_models)

    def test_unpacked_scene_and_invalid_paths(self):
        folder = self.add("open", "scene", "custom.json", "Example")
        entry = folder / "custom.json"
        entry.write_bytes(encode({"objects": [{"model": {"value": "models/mesh.MDL"}}]}))
        self.assertTrue(we.read_project(folder).has_models)
        outside = self.library / "outside.json"
        outside.write_bytes(entry.read_bytes())
        link = self.add("link", "scene", "scene.json", "")
        (link / "scene.json").symlink_to(outside)
        escaped = self.add("escape", "scene", "../outside.json", "")
        (escaped / "scene.pkg").touch()
        self.assertIsNone(we.read_project(link))
        self.assertIsNone(we.read_project(escaped))

    def test_find_and_paste_folders(self):
        steam = self.root / "Steam Library/steamapps"
        collection = steam / "workshop/content/431960"
        item = collection / "345"
        item.mkdir(parents=True)
        (item / "project.json").touch()
        resources = steam / "common/wallpaper_engine/assets"
        for name in ("materials", "shaders"):
            (resources / name).mkdir(parents=True)
        with patch.object(we, "steam_apps", return_value=[self.root / "missing", steam]):
            self.assertEqual(we.find_folders(self.root), (collection, resources))
            self.assertEqual(we.library_path({}, self.root), collection)
        for text in (str(collection), str(steam), str(item), collection.as_uri(),
                     f" '{collection}/' ", str(item / "project.json")):
            self.assertEqual(we.folder_path(text, we.LIBRARY), collection)
        for text in (str(resources), str(resources.parent), resources.as_uri()):
            self.assertEqual(we.folder_path(text, we.ASSETS), resources)
        for text in ("", "file://elsewhere/tmp", "relative/path", "/bad\x00path", str(item)):
            self.assertIsNone(we.folder_path(text, we.ASSETS))

    def test_shared_resources(self):
        with patch.object(we, "steam_apps", return_value=[]):
            self.assertEqual(we.library_path({}, self.root), self.library)
            self.assertIsNone(we.assets_path({}, self.library))
            for part in ("shaders", "materials"):
                (self.library / "assets" / part).mkdir(parents=True)
            self.assertEqual(we.assets_path({}, self.library), self.library / "assets")
            self.assertEqual(we.assets_path({we.ASSETS: self.library / "assets"}, self.root),
                             self.library / "assets")

    def test_portal_alias_kept_in_profile_and_shares_cache(self):
        portal = self.root / "documents"
        portal.symlink_to(self.library, target_is_directory=True)
        scene = self.add("35", "scene", "scene.json", "Park")
        (scene / "scene.pkg").touch()
        video = self.add("12", "video", "clip.mp4", "Snow")
        (video / "clip.mp4").touch()
        park, snow = we.scan(portal)
        self.assertEqual(park.source, portal / "35/project.json")
        self.assertEqual(snow.source, portal / "12/clip.mp4")
        self.assertEqual(we.snapshot(self.root, park.source),
                         we.snapshot(self.root, park.source.resolve()))

    def test_still_uses_preview_then_captured_frame(self):
        scene = self.add("1", "scene", "scene.json", "Park")
        (scene / "scene.pkg").touch()
        source = scene / "project.json"
        Image.new("RGB", (40, 30), "red").save(scene / "preview.jpg")
        with patch("izmaylovo.background.subprocess.run") as ffmpeg:
            original = frame(self.root, source, 0)
            Image.new("RGB", (40, 30), "blue").save(we.snapshot(self.root, source))
            result = frame(self.root, source, 0)
            self.assertNotEqual(original, result)
            with Image.open(result) as image:
                self.assertGreater(image.getpixel((0, 0))[2], 245)
            ffmpeg.assert_not_called()

    def test_animated_preview_skips_black_first_frame(self):
        path = self.root / "preview.gif"
        frames = [Image.new("RGB", (40, 30), color) for color in ("black", "red", "green", "blue")]
        frames[0].save(path, save_all=True, append_images=frames[1:])
        preview = we.preview_image(path, (20, 20))
        self.assertEqual(preview.size, (20, 15))
        self.assertEqual(preview.getpixel((0, 0)), (0, 0, 255))


if __name__ == "__main__":
    unittest.main()
