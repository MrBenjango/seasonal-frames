# SPDX-License-Identifier: GPL-3.0-only
"""Exercise project sharing after the original machine's paths disappear."""

from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

import numpy as np
from PIL import Image

from alignment import ALIGNMENT_VERSION
from project import Adjustment, Alignment, Landmark, Photo, Project, Scene, Warp, load, save
from project_bundle import export_bundle, import_bundle
from video import Renderer, Timeline


def noop(*_args):
    pass


def sample_project(root):
    source = root / "camera originals"
    source.mkdir()
    project = Project(name="Year at the tree", alignment_version=ALIGNMENT_VERSION)
    random = np.random.default_rng(31)
    for month in (1, 2, 3):
        path = source / f"badly named {month}.jpg"
        pixels = random.integers(0, 255, (100, 150, 3), dtype=np.uint8)
        Image.fromarray(pixels).save(path)
        key = sha256(path.read_bytes()).hexdigest()
        project.photos[key] = Photo(key, str(path), path.name, f"2026-{month:02}-03T12:00:00", "capture", 150, 100)
        project.alignments[key] = Alignment([[1, 0, 0], [0, 1, 0]], .2, True)
        project.scenes()[f"2026-{month:02}"] = Scene(key, skipped=month == 2, fixed=True)
    first, second, third = project.photos
    project.reference = first
    project.adjustments[third] = Adjustment(1.25, -.8, .2, 1.01)
    project.warps[third] = Warp(pins=[[80, 60, 81, 59]])
    project.landmarks = [Landmark(70, 45, {first: [70, 45], third: [69, 46]}, first, [second])]
    project.landmark_reference = first
    project.settings.hold = 1.5
    project.settings.loop = True
    project.fades()["2026-01/2026-03"] = 1.25
    return load(save(project, root / "original laptop"))


class BundleTests(unittest.TestCase):
    def setUp(self):
        build = Path(__file__).parent / "build"
        build.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="bundle-test-", dir=build)
        self.root = Path(self.temp.name).resolve()
        self.project = sample_project(self.root)
        self.zip = self.root / "A portable example.zip"

    def tearDown(self):
        self.temp.cleanup()

    def pack(self):
        return export_bundle(self.project, self.zip, noop, noop)

    def test_relocated_archive_keeps_all_photos_edits_and_rendered_frames(self):
        state = deepcopy(asdict(self.project))
        renderer = Renderer(self.project, (300, 200))
        expected = [renderer.frame(t) for t in (0, 1.8, 3.25)]
        self.pack()
        self.assertEqual(state, asdict(self.project))
        with ZipFile(self.zip) as archive:
            manifest = json.loads(archive.read("Seasonal Frames.seasons"))
            self.assertEqual(len(manifest["photos"]), 3)
            self.assertTrue(all(p["path"].startswith("Photos/") for p in manifest["photos"].values()))
            self.assertNotIn(str(self.root), archive.read("Seasonal Frames.seasons").decode())
        other = self.root / "a different username and drive" / "Downloads"
        other.mkdir(parents=True)
        moved = self.zip.rename(other / self.zip.name)
        Path(self.project.folder).rename(self.root / "old laptop unavailable")
        restored = import_bundle(moved, other / "Projects", noop, noop)
        self.assertEqual(len(restored.photos), 3)  # Includes the skipped group.
        self.assertEqual(restored.warps, self.project.warps)
        self.assertEqual(restored.adjustments, self.project.adjustments)
        self.assertEqual(restored.landmarks, self.project.landmarks)
        self.assertEqual(restored.sequences, self.project.sequences)
        self.assertEqual(restored.settings, self.project.settings)
        self.assertEqual(restored.transition_durations, self.project.transition_durations)
        for key, photo in restored.photos.items():
            self.assertEqual(sha256(Path(photo.path).read_bytes()).hexdigest(), key)
            self.assertTrue(Path(photo.path).is_relative_to(restored.folder / "Photos"))
        actual = Renderer(restored, (300, 200))
        for t, frame in zip((0, 1.8, 3.25), expected):
            np.testing.assert_array_equal(actual.frame(t), frame)
        # The .seasons file also works after manually moving the whole folder again.
        again = restored.folder.rename(other / "Moved project")
        self.assertEqual(load(again / "Seasonal Frames.seasons").warps, restored.warps)

    def test_opening_twice_preserves_existing_project(self):
        self.pack()
        parent = self.root / "Downloads"
        first = import_bundle(self.zip, parent, noop, noop)
        sentinel = first.folder / "my later edit.txt"
        sentinel.write_text("Keep this")
        second = import_bundle(self.zip, parent, noop, noop)
        self.assertNotEqual(first.folder, second.folder)
        self.assertEqual(sentinel.read_text(), "Keep this")

    def test_failed_or_cancelled_export_preserves_previous_zip(self):
        self.pack()
        previous = self.zip.read_bytes()
        calls = 0

        def cancel():
            nonlocal calls
            calls += 1
            if calls == 3:
                raise InterruptedError("Cancelled")

        with self.assertRaises(InterruptedError):
            export_bundle(self.project, self.zip, noop, cancel)
        self.assertEqual(self.zip.read_bytes(), previous)
        self.assertFalse(list(self.zip.parent.glob("*.project-zip")))

    def test_cancelled_import_leaves_no_partial_project(self):
        self.pack()
        parent = self.root / "Unpack here"

        def cancel():
            raise InterruptedError("Cancelled")

        with self.assertRaises(InterruptedError):
            import_bundle(self.zip, parent, noop, cancel)
        self.assertEqual(list(parent.iterdir()), [])

    def test_temporary_windows_file_lock_is_retried(self):
        self.pack()
        import os
        rename = os.rename
        attempts = 0

        def briefly_locked(source, destination):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise PermissionError("A newly unpacked photo is still being scanned")
            return rename(source, destination)

        with patch("project_bundle.os.rename", side_effect=briefly_locked), patch("project_bundle.time.sleep"):
            restored = import_bundle(self.zip, self.root / "Scanned photos", noop, noop)
        self.assertEqual(attempts, 3)
        self.assertEqual(restored.warps, self.project.warps)

    def test_rejects_unsafe_or_incomplete_archives(self):
        self.pack()
        complete = self.zip.read_bytes()
        for bad in ("../outside.txt", "C:/outside.txt", "..\\outside.txt", "Photos/CON.txt", "Photos/alias. "):
            with self.subTest(bad=bad):
                self.zip.write_bytes(complete)
                with ZipFile(self.zip, "a") as archive:
                    archive.writestr(bad, "untrusted")
                with self.assertRaises(ValueError):
                    import_bundle(self.zip, self.root / "Unsafe", noop, noop)
        self.zip.write_bytes(complete)
        with ZipFile(self.zip, "a") as archive:
            info = ZipInfo("Photos/link.jpg")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "../../somewhere")
        with self.assertRaises(ValueError):
            import_bundle(self.zip, self.root / "Links", noop, noop)
        with ZipFile(self.zip, "w") as archive:
            archive.writestr("Seasonal Frames.seasons", (self.project.folder / "Seasonal Frames.seasons").read_bytes())
        with self.assertRaises(FileNotFoundError):
            import_bundle(self.zip, self.root / "Incomplete", noop, noop)
        self.assertEqual(list((self.root / "Incomplete").iterdir()), [])

    def test_desktop_share_and_open_zip_actions(self):
        from PySide6.QtWidgets import QApplication
        from main import Window

        app = QApplication.instance() or QApplication(["bundle test", "-platform", "offscreen"])
        window = Window()
        window.project_loaded(self.project)

        def wait_for(check):
            end = time.monotonic() + 30
            while not check():
                app.processEvents()
                if time.monotonic() > end:
                    raise TimeoutError("The project action did not finish.")
                time.sleep(.01)
            app.processEvents()

        try:
            with patch("main.QFileDialog.getSaveFileName", return_value=(str(self.zip), "Project ZIP (*.zip)")), \
                 patch("main.QMessageBox.warning") as warning:
                window.share_zip_action.trigger()
                wait_for(lambda: window.job is None)
                warning.assert_not_called()
            self.assertTrue(self.zip.is_file())
            self.assertEqual(window.project.folder, self.project.folder)
            with patch("main.QFileDialog.getOpenFileName", return_value=(str(self.zip), "")), \
                 patch("main.QFileDialog.getExistingDirectory", return_value=str(self.root / "New laptop")), \
                 patch("main.QMessageBox.warning") as warning:
                window.open_action.click()
                wait_for(lambda: window.job is None)
                warning.assert_not_called()
            self.assertNotEqual(window.project.folder, self.project.folder)
            self.assertEqual(window.project.warps, self.project.warps)
            wait_for(lambda: not window.preview.image.isNull())
            self.assertEqual(Timeline(window.project).duration, Timeline(self.project).duration)
        finally:
            window.dirty = False
            window.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
