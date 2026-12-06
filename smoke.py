# SPDX-License-Identifier: GPL-3.0-only
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from alignment import homogeneous, photo_geometry, prepare, transform
from edge_editor import EdgeEditor
from landmarks import Tracker, displayed_position, fit_landmarks, source_position
from main import Window
from project import Adjustment, Landmark, Project, group_photos, import_photos, load, save, transition_key
from video import Renderer, Timeline, export, shared_crop
from warp_editor import WarpEditor
from widgets import AlignmentEditor, ExportOptions, LandmarkEditor, STYLE, pixel_image


def wait_for(app, check):
    timeout = time.monotonic() + 100
    while not check():
        app.processEvents()
        time.sleep(0.009)
        if time.monotonic() > timeout:
            raise TimeoutError("App did not complete the expected action.")
    app.processEvents()


def fixture(folder, count, attempts):
    folder.mkdir()
    random = np.random.default_rng(42)
    source = np.full((380, 570, 3), (115, 133, 144), dtype=np.uint8)
    for index in range(240):
        point = tuple(int(v) for v in random.integers((0, 0), (570, 380)))
        shade = tuple(int(v) for v in random.integers(45, 230, 3))
        end = (point[0] + index % 53, point[1] + index % 29)
        cv2.rectangle(source, point, end, shade, -1)
    cv2.putText(source, "FIXED SCENE", (25, 220), cv2.FONT_HERSHEY_DUPLEX, 1.65, (15, 30, 50), 3)
    cv2.line(source, (390, 100), (455, 350), (200, 235, 185), 5)
    truth = {}
    for month in range(1, count + 1):
        for choice in range(attempts):
            date = datetime(2026, month, 3 + choice // 6 * 14, 13, 24, choice)
            pose = cv2.getRotationMatrix2D((285, 190), float(random.uniform(-4, 4)), float(random.uniform(.96, 1.06)))
            pose[:, 2] += random.uniform(-15, 15, 2)
            frame = source.copy()
            # Leave persistent structure while changing colour and part of the scene.
            frame = np.clip(frame.astype(np.float32) * (0.85 + month * 0.015), 0, 255).astype(np.uint8)
            cv2.circle(frame, (90 + 10 * month, 87), 26, (45 + month * 10, 90, 130), -1)
            frame = cv2.warpAffine(frame, pose, (570, 380))
            name = f"photo-{random.integers(1000000, 9999999)}.jpg"
            info = Image.Exif()
            info[36867] = date.strftime("%Y:%m:%d %H:%M:%S")
            Image.fromarray(frame).save(folder / name, quality=95, exif=info)
            truth[name] = pose
    return truth


def no_progress(*_args):
    pass


def check_output(path, duration):
    encoder = imageio_ffmpeg.get_ffmpeg_exe()
    result = subprocess.run([encoder, "-hide_banner", "-i", str(path), "-f", "null", "-"], capture_output=True)
    output = result.stderr.decode("utf-8", "replace")
    assert result.returncode == 0, output
    assert "Video: h264" in output, output
    assert f"Duration: 00:00:{duration:05.2f}" in output, output


def terms(project):
    return [scene.photo for scene in project.scenes().values() if not scene.skipped]


def check_scrub(app, window):
    slider = window.scrubber
    y = slider.height() // 2
    QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=QPoint(6, y))
    assert slider.isSliderDown()
    for fraction in (.25, .80, .39, .72):
        QTest.mouseMove(slider, QPoint(6 + round((slider.width() - 12) * fraction), y))
        assert abs(window.position / window.timeline.duration - fraction) < .005
    QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=QPoint(slider.width() - 6, y))
    assert not slider.isSliderDown() and window.position == window.timeline.duration
    renderer = window.renderer
    expected = pixel_image(Renderer(window.project, renderer.size, renderer.crop).frame(window.position))
    wait_for(app, lambda: window.preview.image == expected)
    slider.setValue(0)
    assert window.position == 0


def check_warp(window, project, key, compare):
    editor = WarpEditor(window, project, key, compare, "Edited photo", "Reference")
    editor.show()
    QApplication.processEvents()
    assert not editor.view.image.isNull()
    corner = np.asarray(editor.view.handles[0])
    editor.pick(*corner)
    editor.move(*(corner + (9, 5)))
    assert len(editor.warp.corners) == 4
    editor.mode.setCurrentIndex(1)
    width, height = editor.canvas
    near = np.array([width * .75, height * .68])
    far = np.array([width * .18, height * .23])
    base = photo_geometry(project, key, warp=editor.warp)
    raw_near, raw_far = base.inverse([near, far])
    editor.pick(*near)
    target = near + (6, -3)
    editor.move(*target)
    assert len(editor.warp.pins) == 1
    warp = photo_geometry(project, key, warp=editor.warp)
    assert np.allclose(warp.forward([raw_near, raw_far]), [target, far], atol=.005)
    assert np.allclose(warp.inverse([target, far]), [raw_near, raw_far], atol=.005)
    editor.close()
    # Save the edits through the same path used by the app and reuse them for the export test.
    project.warps[key] = editor.warp
    return load(save(project, project.folder))


def check_edge_alignment(window, project, key, compare):
    groups = {scene.photo: group for group, scene in project.scenes().items()}
    editor = AlignmentEditor(window, project, shared_crop(project, terms(project)), groups[key], groups[compare])
    original = project.warps[key]
    outcome = []

    def exercise_dialog():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, EdgeEditor)
            assert not dialog.preview.isEnabled()
            width, height = dialog.canvas
            targets = np.array([[width * .67, height * .22], [width * .75, height * .40]])
            clicked = targets + [(5, -2), (7, 1)]
            for reference, moving in zip(targets, clicked):
                dialog.place_point(0, *(reference / dialog.canvas))
                dialog.place_point(1, *(moving / dialog.canvas))
            assert dialog.preview.isEnabled()
            dialog.preview.click()
            assert dialog.apply.isEnabled() and not dialog.overlay.image.isNull()
            after = dialog.overlay.image.copy()
            dialog.before.setChecked(True)
            assert dialog.overlay.image != after
            assert editor.draft.warps[key] == original
            dialog.apply.click()
            outcome.append((targets, clicked))
        except Exception as error:
            outcome.append(error)
            dialog.reject()

    QTimer.singleShot(0, exercise_dialog)
    editor.edge_button.click()
    assert outcome, "The edge editor did not open."
    if isinstance(outcome[0], Exception):
        raise outcome[0]
    targets, clicked = outcome[0]
    previous = photo_geometry(project, key)
    fixed = photo_geometry(editor.draft, key)
    assert np.allclose(fixed.forward(previous.inverse(clicked)), targets, atol=.01)
    assert editor.draft.warps[key].corners == original.corners
    assert editor.draft.warps[key].pins[:len(original.pins)] == original.pins
    assert project.warps[key] == original and editor.draft.landmarks == project.landmarks
    updated = load(save(editor.draft, project.folder))
    assert updated.warps == editor.draft.warps
    return updated


def main():
    source = Path(__file__).resolve().parent
    root = source / "build"
    root.mkdir(exist_ok=True)
    temp = tempfile.TemporaryDirectory(prefix="seasonal-smoke-", dir=root)
    base = Path(temp.name)
    tempfile.tempdir = str(base)
    count, attempts = (12, 10) if "--full" in sys.argv else (4, 3)
    originals = base / "source photos"
    truth = fixture(originals, count, attempts)

    app = QApplication([sys.argv[0], "-platform", "offscreen"])
    from PySide6.QtGui import QFontDatabase
    for face in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
        QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{face}")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    options = ExportOptions(window)
    assert options.max_bytes() is None and not options.limit.isEnabled()
    options.mode.setCurrentText("Limit file size")
    assert options.limit.isEnabled() and options.max_bytes() == 19_900_000
    options.limit.setValue(8.25)
    assert options.max_bytes() == 8_250_000
    options.close()
    window.show()
    app.processEvents()
    assert window.pages.currentIndex() == 0
    if "--capture" in sys.argv:
        window.grab().save(str(root / "start.png"))

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(originals))])
    start = QDragEnterEvent(window.rect().center(), Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.dragEnterEvent(start)
    assert start.isAccepted()
    drop = QDropEvent(QPointF(window.rect().center()), Qt.DropAction.CopyAction, mime,
                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.dropEvent(drop)
    wait_for(app, lambda: window.job is None)
    assert window.pages.currentIndex() == 1
    assert len(window.project.photos) == count * attempts
    assert len(group_photos(window.project)) == count
    assert all(photo.date_source == "capture" for photo in window.project.photos.values())
    window.generate.click()
    wait_for(app, lambda: window.job is None)
    assert window.pages.currentIndex() == 2
    wait_for(app, lambda: not window.preview.image.isNull())
    check_scrub(app, window)
    project = window.project
    assert len(window.timeline.keys) == count
    assert window.timeline.duration == 3 * count
    assert not window.checks.isVisible()
    point = np.array([[80, 53], [515, 67], [300, 185], [90, 325], [505, 328]])
    errors = []
    for key, photo in project.photos.items():
        expected = (homogeneous(truth[project.photos[project.reference].name]) @
                    np.linalg.inv(homogeneous(truth[photo.name])))[:2]
        actual = np.array(project.alignments[key].matrix)
        errors.append(float(np.max(np.linalg.norm(transform(point, expected) - transform(point, actual), axis=1))))
    assert max(errors) < 2, max(errors)
    if "--capture" in sys.argv:
        window.grab().save(str(root / "preview.png"))

    groups = list(group_photos(project))
    opening_pair = (groups[0], groups[1])
    editor = AlignmentEditor(window, project, shared_crop(project, terms(project)), groups[1], groups[0], opening_pair)
    editor.show()
    wait_for(app, lambda: not editor.refresh.isActive())
    assert not editor.overlay.image.isNull()
    assert editor.mix.value() == 50
    opening = []

    def record_opening_pair():
        dialog = app.activeModalWidget()
        try:
            if isinstance(dialog, LandmarkEditor):
                opening.append((dialog.reference_key(), dialog.photo,
                                [dialog.reference_picker.itemData(row) for row in range(dialog.reference_picker.count())]))
        finally:
            if dialog is not None:
                dialog.reject()

    QTimer.singleShot(0, record_opening_pair)
    editor.markers.click()
    assert opening == [(project.scenes()[groups[0]].photo, project.scenes()[groups[1]].photo, terms(project))]
    select = min(1, editor.photos.count() - 1)
    editor.photos.setCurrentRow(select)
    edited = editor.scene().photo
    editor.values["x"].setValue(2.5)
    editor.values["rotation"].setValue(0.4)
    editor.target.setCurrentIndex(2)
    editor.include.setChecked(False)
    assert not editor.markers.isEnabled()
    editor.target.setCurrentIndex(1)
    wait_for(app, lambda: not editor.refresh.isActive())
    if "--capture" in sys.argv:
        editor.grab().save(str(root / "alignment-editor.png"))
    editor.override_fade.setChecked(True)
    editor.fade_length.setValue(0.5)
    editor.apply_changes()
    draft = editor.draft
    draft.settings.fade = 5
    draft.settings.fade_in = True
    draft.settings.fade_out = True
    assert draft.adjustments[edited] == Adjustment(x=2.5, rotation=0.4)
    assert draft.fades()[transition_key(*opening_pair)] == 0.5
    assert Timeline(draft).duration == 5 * (count + 1) - 4.5
    assert draft.scenes()[groups[2]].skipped
    draft.settings.hold = 1.5
    selected_count = count - 1
    timeline = Timeline(draft)
    assert timeline.duration == 10 + selected_count * 1.5 + (selected_count - 2) * 5 + 0.5
    assert timeline.clips[1].first == timeline.clips[1].second
    assert timeline.clips[1].end - timeline.clips[1].start == 1.5
    assert timeline.clips[2].end - timeline.clips[2].start == 0.5
    looping = deepcopy(draft)
    looping.settings.loop = True
    looping.fades()[transition_key(groups[-1], groups[0])] = 0.75
    closing = Timeline(looping).clips[-1]
    assert closing.second_group == groups[0]
    assert closing.end - closing.start == 0.75

    with_markers = deepcopy(draft)
    width, height = project.photos[project.reference].width, project.photos[project.reference].height
    markers = [(80.0, 200.0), (184.0, 200.0), (440.0, 316.0), (387.0, 95.0)]
    originals_at_markers = [source_position(with_markers, edited, point) for point in markers]
    with_markers.adjustments[edited] = Adjustment(x=14, y=-9, rotation=4, scale=1.045)
    editor = LandmarkEditor(window, with_markers, edited)
    editor.show()
    app.processEvents()
    for point, raw in zip(markers, originals_at_markers):
        editor.add_marker(point[0] / width, point[1] / height)
        current_x, current_y = displayed_position(with_markers, edited, raw)
        editor.place_marker(current_x / width, current_y / height)
    editor.align_current()
    aligned = editor.draft
    assert len(aligned.landmarks) == 4
    assert aligned.adjustments[edited] != with_markers.adjustments[edited]
    assert abs(aligned.adjustments[edited].x - 2.5) < 1e-6
    assert abs(aligned.adjustments[edited].rotation - 0.4) < 1e-6
    assert editor.status.text() == "Aligned using 4 of 4 visible markers."
    if "--capture" in sys.argv:
        editor.grab().save(str(root / "markers.png"))
    editor.close()

    automatic = deepcopy(project)
    automatic.adjustments[edited] = Adjustment(x=11, y=-7)
    automatic.landmarks = [Landmark(*point) for point in markers]
    found = Tracker(automatic).observe(edited)
    assert found >= 2, found
    for marker in automatic.landmarks:
        if edited in marker.observations:
            x, y = displayed_position(automatic, edited, marker.observations[edited])
            assert abs(x - marker.x - 11) < 2.0
            assert abs(y - marker.y + 7) < 2.0
    alternate = draft.scenes()[groups[0]].photo
    next_photo = draft.scenes()[groups[3]].photo
    review = deepcopy(draft)
    review.adjustments[edited] = Adjustment(x=14, y=-9, rotation=4, scale=1.045)
    editor = LandmarkEditor(window, review, edited)
    editor.show()
    options = [editor.reference_picker.itemData(row) for row in range(editor.reference_picker.count())]
    assert options == terms(draft)
    assert [editor.photo_picker.itemData(row) for row in range(editor.photo_picker.count())] == options
    editor.reference_picker.setCurrentIndex(editor.reference_picker.findData(next_photo))
    assert editor.draft.landmark_reference == next_photo
    assert editor.draft.reference == project.reference
    editor.reference_picker.setCurrentIndex(editor.reference_picker.findData(alternate))
    for point, raw in zip(markers, originals_at_markers):
        editor.add_marker(point[0] / width, point[1] / height)
        current_x, current_y = displayed_position(review, edited, raw)
        editor.place_marker(current_x / width, current_y / height)

    selected = editor.selected_marker()
    raw = selected.observations[edited].copy()
    editor.nudge_marker(1, 0)
    assert selected.observations[edited] == [raw[0] + 1, raw[1]]
    editor.nudge_marker(-1, 0)
    selected.observations[edited] = [raw[0] + 40, raw[1] - 40]
    editor.hidden.setChecked(True)
    assert edited in selected.hidden
    assert selected.observations[edited][0] == raw[0] + 40
    result = fit_landmarks(editor.draft, edited, alternate)
    assert result.used == 3 and result.adjustment is not None
    assert all(marker.reference_photo == alternate for marker in editor.draft.landmarks)
    app.processEvents()
    editor.reference.cursor_point = editor.reference.surface.center()
    editor.reference.update()
    if "--capture" in sys.argv:
        assert editor.grab().save(str(root / "marker-magnifier.png"))
    assert editor.apply_next.isEnabled()
    editor.align_next()
    assert editor.photo == next_photo
    assert editor.reference_key() == edited
    assert len(editor.reference.marks) == 3 and editor.current.marks == []
    editor.find.click()
    assert len(editor.current.marks) >= 2 and len(editor.current.marks) <= 3
    assert editor.draft.landmark_reference == alternate
    assert editor.draft.reference == project.reference
    assert abs(editor.draft.adjustments[edited].x - 2.5) < 1e-6
    assert editor.reference.original.shape[1] == review.photos[edited].width
    snow_test = deepcopy(editor.draft)
    snow = base / "Obscured project reference.png"
    Image.new("RGB", (width, height), "white").save(snow)
    if snow_test.reference == alternate:
        snow_test.reference = next(key for key in snow_test.photos if key not in (edited, alternate))
    snow_test.photos[snow_test.reference].path = str(snow)
    for marker in snow_test.landmarks:
        marker.observations.pop(edited, None)
    assert Tracker(snow_test, alternate).observe(edited) >= 2
    assert edited not in snow_test.landmarks[-1].observations
    draft.landmarks = editor.draft.landmarks
    draft.landmark_reference = alternate
    editor.close()

    long_gap = deepcopy(draft)
    review_late = long_gap.scenes()[groups[-1 if count == 4 else 6]].photo
    long_gap.adjustments[alternate] = Adjustment(x=6, y=-4)
    long_gap.adjustments[review_late] = Adjustment(x=-11, y=5)
    editor = LandmarkEditor(window, long_gap, edited, alternate)
    editor.photo_picker.setCurrentIndex(editor.photo_picker.findData(review_late))
    for marker in editor.draft.landmarks:
        marker.observations[review_late] = source_position(project, review_late, (marker.x, marker.y))
    assert editor.align_current()
    changes = {key for key, value in editor.draft.adjustments.items() if value != long_gap.adjustments.get(key)}
    assert changes == {review_late}
    fit = editor.draft.adjustments[review_late]
    assert abs(fit.x - 6) < 1e-6 and abs(fit.y + 4) < 1e-6
    if count > 4:
        editor.align_next()
        assert editor.reference_key() == review_late
        assert editor.photo == long_gap.scenes()[groups[7]].photo
    editor.close()

    manifest = save(draft, base / "Year at the tree")
    originals.rename(base / "Moved originals")
    copied = base / "Portable copy"
    shutil.copytree(manifest.parent, copied)
    restored = load(copied / manifest.name)
    assert Path(restored.photos[edited].path).parent == copied / "Photos"
    assert restored.adjustments[edited] == draft.adjustments[edited]
    assert restored.landmarks == draft.landmarks
    assert restored.landmark_reference == alternate
    assert edited in restored.landmarks[-1].hidden
    assert restored.fades() == draft.fades()
    assert restored.settings.hold == 1.5
    assert restored.scenes()[groups[1]].photo == edited
    assert restored.scenes()[groups[2]].skipped
    legacy_data = json.loads((copied / manifest.name).read_text(encoding="utf-8"))
    legacy_data["settings"].pop("hold")
    legacy_data.pop("landmarks")
    legacy_data.pop("landmark_reference")
    legacy_data.pop("transition_durations")
    legacy_path = copied / "Previous version.seasons"
    legacy_path.write_text(json.dumps(legacy_data), encoding="utf-8")
    legacy = load(legacy_path)
    assert legacy.settings.hold == 0
    assert legacy.landmarks == []
    assert Timeline(legacy).duration == 5 * (count + 1)
    previous_markers = json.loads((copied / manifest.name).read_text(encoding="utf-8"))
    previous_markers.pop("landmark_reference")
    for marker in previous_markers["landmarks"]:
        marker.pop("hidden")
        marker.pop("reference_photo")
    legacy_path.write_text(json.dumps(previous_markers), encoding="utf-8")
    legacy = load(legacy_path)
    assert len(legacy.landmarks) == 4
    assert all(marker.hidden == [] and marker.reference_photo == "" for marker in legacy.landmarks)

    reference = restored.reference
    first, second = terms(restored)[:2]
    old = {key: scene.photo for key, scene in restored.scenes().items()}
    extra = base / "Another month.jpg"
    with Image.open(restored.photos[second].path) as photo:
        extra_exif = photo.getexif()
        extra_exif[36867] = "2027:01:10 14:32:00"
        photo.save(extra, quality=96, exif=extra_exif)
    new, errors_read, duplicates = import_photos([extra], restored.photos, no_progress)
    assert not errors_read and not duplicates and len(new) == 1
    restored.photos.update(new)
    prepare(restored, no_progress, no_progress)
    assert restored.reference == reference
    assert all(restored.scenes()[key].photo == value for key, value in old.items())
    assert restored.adjustments[edited] == Adjustment(x=2.5, rotation=0.4)
    assert len(restored.scenes()) == count + 1
    assert restored.scenes()[groups[2]].skipped

    updated = check_warp(window, restored, first, second)
    assert updated.warps == restored.warps
    restored = check_edge_alignment(window, updated, first, second)
    restored.settings.fade = 0.25
    restored.settings.hold = 0.5
    renderer = Renderer(restored, (560, 374))
    assert renderer.badge(first).shape == renderer.badge(second).shape
    assert np.all(renderer.frame(0) == 0)
    assert np.all(renderer.frame(renderer.timeline.duration) == 0)
    destination = base / "Sample.mp4"
    export(restored, destination, no_progress, no_progress, fps=24, max_size=640)
    check_output(destination, renderer.timeline.duration)
    assert destination.stat().st_size > 20_000
    limit = max(30_000, min(200_000, destination.stat().st_size // 2))
    capped = base / "Capped sample.mp4"
    export(restored, capped, no_progress, no_progress, fps=24, max_size=640, max_bytes=limit)
    check_output(capped, renderer.timeline.duration)
    assert 0 < capped.stat().st_size <= limit
    verified = capped.read_bytes()
    try:
        export(restored, capped, no_progress, no_progress, fps=24, max_size=640, max_bytes=1)
    except ValueError as error:
        assert "size limit" in str(error)
    else:
        raise AssertionError("An impossible cap should be rejected.")
    assert capped.read_bytes() == verified
    print(f"{count * attempts} photos, {count} groups, worst measured alignment error {max(errors):.2f}px")
    print("Verified saved projects, alignment edits, and both standard and file-size-limited MP4 export.")
    window.dirty = False
    window.close()
    tempfile.tempdir = None
    temp.cleanup()


if __name__ == "__main__":
    main()
