"""Use only synthetic projects and never touch the live Cinnamon session."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from izmaylovo import workshop
from izmaylovo.lock_player import command, WebJob
from izmaylovo.player.web_resources import copy_local_storage


class LockPlayerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.videos = self.root / "Видео"
        self.videos.mkdir()
        self.library = self.root / "Wallpaper Engine"
        self.folder = self.library / "123"
        self.folder.mkdir(parents=True)
        self.portal = self.root / "docs"
        self.portal.symlink_to(self.library, target_is_directory=True)
        self.name = "lock-12345678-1234-1234-1234-123456789abc.rgb"
        self.config = {"mode": "MODE_VIDEO", "lock_video": True,
                       workshop.LIBRARY: str(self.portal)}

    def launch(self, path, name=None, width=1280, height=534, fps=15):
        self.config.setdefault("data_source", {"HDMI": str(path)})
        return command(self.config, self.videos, self.root, str(path),
                       name or self.name, width, height, fps)

    def test_scene_hidden_and_silent(self):
        for part in ("shaders", "materials"):
            (self.root / "assets" / part).mkdir(parents=True)
        self.config[workshop.ASSETS] = str(self.root / "assets")
        (self.folder / "project.json").write_text('{"type":"scene"}')
        (self.folder / "scene.pkg").touch()
        source = self.portal / "123/project.json"
        args, env = self.launch(source, fps=23)
        self.assertEqual(args[:3], ["izmaylovo-scene", "--window", "0x0x1280x534"])
        self.assertEqual(args[args.index("--fps") + 1], "23")
        self.assertIn("--disable-mouse", args)
        self.assertIn("--silent", args)
        self.assertEqual(env["IZMAYLOVO_LOCK_FRAME"], str(self.root / self.name))
        self.assertEqual(env["IZMAYLOVO_SPEED"], "100")
        for value, expected in ((10, "10"), (200, "200"), (201, "100"), (True, "100")):
            self.config["playback_speed"] = value
            self.assertEqual(self.launch(source)[1]["IZMAYLOVO_SPEED"], expected)
        prefs = {"9": {"visible": {"example": 3}}}
        self.config["workshop_script_values"] = {str(source): prefs}
        self.assertEqual(json.loads(self.launch(source)[1]["IZMAYLOVO_SCENE_VALUES"]), prefs)
        self.assertEqual(workshop.scene_values(self.config, "/other"), "{}")
        del self.config[workshop.ASSETS]
        with patch.object(workshop, "steam_apps", return_value=[]), self.assertRaises(ValueError):
            self.launch(source)

    def test_workshop_video_and_local_video(self):
        (self.folder / "project.json").write_text(json.dumps({"type": "video", "file": "a b.mp4"}))
        for path in (self.portal / "123/a b.mp4", self.videos / "снег.mp4"):
            path.touch()
            self.config["data_source"] = {"Default": str(path)}
            args, env = self.launch(path)
            self.assertEqual(args[0], "ffmpeg")
            self.assertIn(str(path), args)
            self.assertIn("-an", args)
            self.assertEqual(args[-1], str(self.root / self.name))
            self.assertFalse(env)

    def test_web_project_uses_local_entry_and_lock_settings(self):
        meta = self.folder / "project.json"
        meta.write_text('{"type":"web","file":"index.html"}')
        page = self.folder / "index.html"
        page.touch()
        job = self.launch(self.portal / "123/project.json", fps=14)
        self.assertIsInstance(job, WebJob)
        self.assertEqual(job.project.web_entry, page)
        self.assertEqual(job.output, self.root / self.name)
        self.assertEqual((job.width, job.height, job.fps), (1280, 534, 14))
        with self.assertRaises(ValueError):
            self.launch(meta)  # Only the selected portal path is authorized.
        self.config["data_source"] = {"Default": str(page)}
        with self.assertRaises(ValueError):
            self.launch(page)
        self.config["data_source"] = {"Default": str(meta)}
        self.config["mode"] = "MODE_WEBPAGE"
        with self.assertRaises(ValueError):
            self.launch(meta)
        self.config["mode"] = "MODE_VIDEO"
        meta.write_text('{"type":"web","file":"https://example.org/index.html"}')
        with self.assertRaises(ValueError):
            self.launch(meta)

    def test_web_storage_snapshot_is_private_and_includes_wal(self):
        relative = Path("localstorage/izwall_project_0.localstorage")
        original = self.root / "desktop"
        private = self.root / "lock"
        copy_local_storage(original, private)
        self.assertFalse(private.exists())
        (original / relative.parent).mkdir(parents=True)
        (original / relative.parent / "other.localstorage").touch()
        desktop = sqlite3.connect(original / relative)
        self.addCleanup(desktop.close)
        desktop.execute("PRAGMA journal_mode=WAL")
        desktop.execute("CREATE TABLE settings (zoom INTEGER)")
        desktop.execute("INSERT INTO settings VALUES (174)")
        desktop.commit()
        copy_local_storage(original, private)
        self.assertEqual(list((private / relative.parent).iterdir()), [private / relative])
        lock = sqlite3.connect(private / relative)
        self.addCleanup(lock.close)
        query = "SELECT zoom FROM settings"
        self.assertEqual(lock.execute(query).fetchone(), (174,))
        lock.execute("UPDATE settings SET zoom=110")
        lock.commit()
        self.assertEqual(desktop.execute(query).fetchone(), (174,))
        desktop.execute("UPDATE settings SET zoom=150")
        desktop.commit()
        self.assertEqual(lock.execute(query).fetchone(), (110,))

    def test_speed_does_not_change_fps(self):
        video = self.videos / "video.mp4"
        video.touch()
        for percent in (10, 100, 175, 200):
            self.config["playback_speed"] = percent
            args, _ = self.launch(video, fps=17)
            rate = str(percent / 100)
            self.assertNotIn("-readrate", args)
            self.assertTrue(args[args.index("-vf") + 1].endswith(",realtime"))
            self.assertIn(f"setpts=(PTS-STARTPTS)/{rate},fps=17,", args[args.index("-vf") + 1])

    def test_reject_unselected_and_unrelated_files(self):
        other = self.folder / "unrelated.mp4"
        other.touch()
        (self.folder / "project.json").write_text('{"type":"web"}')
        with self.assertRaises(ValueError):
            self.launch(other)
        local = self.videos / "local.mp4"
        local.touch()
        with self.assertRaises(ValueError):
            self.launch(local)
        self.config.update(lock_video=False, data_source={"Default": str(local)})
        with self.assertRaises(ValueError):
            self.launch(local)

    def test_invalid_frame(self):
        video = self.videos / "video.mp4"
        video.touch()
        for bad in (dict(name="../lock.rgb"), dict(width=1281), dict(height=0), dict(fps=61)):
            with self.assertRaises(ValueError):
                self.launch(video, **bad)


if __name__ == "__main__":
    unittest.main()
