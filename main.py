# SPDX-License-Identifier: GPL-3.0-only
"""Seasonal Frames desktop application."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from pathlib import Path
import re
import sys
import time

from PySide6.QtCore import QSignalBlocker, QStandardPaths, QTimer, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
    QMainWindow, QMenu, QMessageBox, QProgressBar, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from alignment import ALIGNMENT_VERSION, basis_size, needs_alignment_retry, prepare
from jobs import Cancelled, Job, PreviewWorker
from project import Project, SUFFIXES, group_photos, group_title, import_photos, load, save
from project_bundle import export_bundle, import_bundle
from video import Renderer, Timeline, export, output_size, shared_crop
from widgets import AlignmentEditor, ExportOptions, FrameView, SettingsPanel, STYLE, TimelineSlider, button, clock, label, pixel_image


TITLE = "Seasonal Frames"
PHOTO_FILTER = "Photos (" + " ".join("*" + suffix for suffix in sorted(SUFFIXES)) + ")"
PROJECT_FILTER = "Seasonal Frames project (*.seasons *.zip)"


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.resize(1080, 755)
        self.setMinimumSize(760, 580)
        self.setAcceptDrops(True)
        self.project = Project()
        self.renderer = None
        self.timeline = None
        self.job = None
        self.dirty = False
        self.position = 0.0
        self.started = 0.0
        self.resume_after_scrub = False
        self.preview_worker = PreviewWorker(self)
        self.preview_worker.rendered.connect(self.show_preview_frame)
        self.preview_worker.failed.connect(self.show_preview_error)
        self.preview_worker.start()
        self.pictures_directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation))
        self.last_directory = self.pictures_directory
        self.playback = QTimer(self)
        self.playback.setInterval(33)
        self.playback.timeout.connect(self.tick)

        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(body)
        top = QFrame()
        top.setObjectName("top")
        bar = QHBoxLayout(top)
        bar.setContentsMargins(16, 9, 16, 9)
        self.title = label(TITLE)
        bar.addWidget(self.title, 1)
        self.open_action = button("Open project")
        self.open_action.clicked.connect(self.open_project)
        self.save_action = button("Save project")
        self.save_action.clicked.connect(self.save_requested)
        self.copy_action = button("Share project")
        self.copy_action.setToolTip("Keep the project, all photos and alignment edits together in one ZIP for another computer.")
        share_menu = QMenu(self.copy_action)
        self.share_zip_action = share_menu.addAction("Export project ZIP…")
        self.share_zip_action.triggered.connect(self.export_project_zip)
        share_menu.addAction("Save a copy to a folder…", self.save_copy)
        self.copy_action.setMenu(share_menu)
        self.add_action = button("Add photos")
        self.add_action.clicked.connect(self.browse_files)
        for control in (self.open_action, self.save_action, self.copy_action, self.add_action):
            bar.addWidget(control)
        root.addWidget(top)

        self.pages = QStackedWidget()
        self.pages.addWidget(self.make_start())
        self.pages.addWidget(self.make_setup())
        self.pages.addWidget(self.make_preview())
        root.addWidget(self.pages, 1)

        self.progress_frame = QFrame()
        self.progress_frame.setObjectName("progressBar")
        progress_row = QHBoxLayout(self.progress_frame)
        progress_row.setContentsMargins(16, 7, 16, 7)
        self.progress_label = label()
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.cancel_action = button("Cancel")
        self.cancel_action.clicked.connect(self.cancel_job)
        progress_row.addWidget(self.progress_label)
        progress_row.addWidget(self.progress_bar, 1)
        progress_row.addWidget(self.cancel_action)
        self.progress_frame.hide()
        root.addWidget(self.progress_frame)
        self.status = label("", "muted")
        self.status.setContentsMargins(16, 5, 16, 7)
        self.status.setWordWrap(True)
        self.status.hide()
        root.addWidget(self.status)
        self.show_start()

    def make_start(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 30, 28, 30)
        box = QFrame()
        box.setObjectName("drop")
        content = QVBoxLayout(box)
        content.setContentsMargins(22, 22, 22, 22)
        content.setSpacing(14)
        content.addStretch()
        align = Qt.AlignmentFlag.AlignHCenter
        content.addWidget(label("Add photos", "heading"), 0, align)
        content.addWidget(label("Drop photos or a folder here", "subtitle"), 0, align)
        actions = QHBoxLayout()
        browse = button("Browse files", primary=True)
        browse.clicked.connect(self.browse_files)
        folder = button("Browse folder")
        folder.clicked.connect(self.browse_folder)
        actions.addStretch()
        actions.addWidget(browse)
        actions.addWidget(folder)
        actions.addStretch()
        content.addLayout(actions)
        content.addStretch()
        layout.addWidget(box)
        return page

    def make_setup(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(32, 26, 32, 26)
        column.addWidget(label("Video settings", "heading"))
        self.import_summary = label("", "subtitle")
        column.addWidget(self.import_summary)
        self.date_action = button("Review capture dates")
        self.date_action.clicked.connect(self.review_dates)
        column.addWidget(self.date_action, 0, Qt.AlignmentFlag.AlignLeft)
        self.setup_options = SettingsPanel()
        self.setup_options.setMaximumWidth(580)
        self.setup_options.changed.connect(self.refresh_summary)
        column.addWidget(self.setup_options)
        self.generate = button("Generate preview", primary=True)
        self.generate.clicked.connect(self.generate_preview)
        column.addWidget(self.generate, 0, Qt.AlignmentFlag.AlignLeft)
        column.addStretch()
        return page

    def make_preview(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(16, 14, 16, 16)
        column.setSpacing(9)
        self.preview = FrameView()
        column.addWidget(self.preview, 1)
        self.empty_preview = label("All photo groups are skipped. Open the editor to include a group.", "muted")
        self.empty_preview.setWordWrap(True)
        column.addWidget(self.empty_preview)
        information = QHBoxLayout()
        self.transition = label("", "muted")
        information.addWidget(self.transition, 1)
        self.preview_dates = button("Review capture dates")
        self.preview_dates.clicked.connect(self.review_dates)
        information.addWidget(self.preview_dates)
        self.play_time = label("", "muted")
        information.addWidget(self.play_time)
        column.addLayout(information)
        self.scrubber = TimelineSlider()
        self.scrubber.valueChanged.connect(self.seek)
        self.scrubber.sliderPressed.connect(self.begin_scrub)
        self.scrubber.sliderReleased.connect(self.end_scrub)
        column.addWidget(self.scrubber)
        controls = QHBoxLayout()
        self.play = button("Play")
        self.play.clicked.connect(self.toggle_play)
        controls.addWidget(self.play)
        self.options = button("Video settings")
        self.options.clicked.connect(self.change_video_settings)
        controls.addWidget(self.options)
        self.edit = button("Edit this fade")
        self.edit.clicked.connect(self.edit_alignment)
        controls.addWidget(self.edit)
        self.checks = QToolButton()
        self.checks.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        controls.addWidget(self.checks)
        controls.addStretch()
        self.export_action = button("Export MP4", primary=True)
        self.export_action.clicked.connect(self.export_video)
        controls.addWidget(self.export_action)
        column.addLayout(controls)
        return page

    def notice(self, text):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def update_toolbar(self):
        unlocked = self.job is None
        has_photos = bool(self.project.photos)
        self.title.setText(self.project.name if self.project.photos else TITLE)
        self.setWindowTitle(f"{self.project.name} — {TITLE}" if self.project.photos else TITLE)
        self.open_action.setEnabled(unlocked)
        self.add_action.setEnabled(unlocked)
        self.add_action.setVisible(has_photos)
        self.save_action.setVisible(has_photos)
        self.save_action.setEnabled(unlocked and has_photos)
        self.copy_action.setVisible(has_photos)
        self.copy_action.setEnabled(unlocked and has_photos)

    def show_start(self):
        self.pages.setCurrentIndex(0)
        self.update_toolbar()

    def show_setup(self):
        self.pages.setCurrentIndex(1)
        self.setup_options.set_options(self.project.settings)
        self.refresh_summary()
        self.update_toolbar()

    def refresh_summary(self):
        photos = sorted(self.project.photos.values(), key=lambda photo: photo.taken)
        if not photos:
            return
        start, end = (photos[0].date, photos[-1].date)
        draft = Project(photos=self.project.photos, settings=self.setup_options.options())
        count = len(group_photos(draft))
        groups = f"{count} group" + ("s" if count != 1 else "")
        dates = f"{start.day} {start:%b %Y} – {end.day} {end:%b %Y}"
        self.import_summary.setText(f"{len(photos):,} photos  ·  {groups}  ·  {dates}")
        undated = sum(photo.date_source == "file" for photo in photos)
        self.date_action.setText(f"Review {undated} photo{'s' if undated != 1 else ''} using file dates")
        self.date_action.setVisible(undated > 0)

    def start_job(self, action, callback, initial, can_cancel=True):
        if self.job is not None:
            return
        self.stop_playback()
        job = Job(action, self)
        self.job = job
        self.pages.setEnabled(False)
        self.update_toolbar()
        self.notice("")
        self.progress_frame.show()
        self.update_progress(0, 0, initial)
        self.cancel_action.setVisible(can_cancel)
        self.cancel_action.setEnabled(can_cancel)
        job.progress.connect(self.update_progress)
        job.finished.connect(lambda: self.finish_job(job, callback))
        job.start()

    def update_progress(self, value, total, text):
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(value)
        self.progress_label.setText(f"{text}  {value:,}/{total:,}" if total else text)

    def cancel_job(self):
        if self.job is not None:
            self.job.cancelled.set()
            self.cancel_action.setEnabled(False)
            self.progress_label.setText("Cancelling…")

    def finish_job(self, job, callback):
        self.job = None
        self.progress_frame.hide()
        self.pages.setEnabled(True)
        try:
            if isinstance(job.error, Cancelled):
                self.notice("Cancelled")
            elif job.error is not None:
                QMessageBox.warning(self, TITLE, str(job.error))
            else:
                callback(job.result)
        finally:
            self.update_toolbar()
            job.deleteLater()

    def browse_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add photos", str(self.last_directory), PHOTO_FILTER)
        if files:
            self.last_directory = Path(files[0]).parent
            self.add_paths(files)

    def browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a photo folder", str(self.last_directory))
        if folder:
            self.last_directory = Path(folder)
            self.add_paths([folder])

    def dragEnterEvent(self, event):
        if self.job is None and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.job is None:
            paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
            if paths:
                self.add_paths(paths)
                event.acceptProposedAction()

    def add_paths(self, paths):
        draft = deepcopy(self.project)
        had_preview = self.pages.currentIndex() == 2
        location = self.remember_position()
        if self.pages.currentIndex() == 1:
            draft.settings = self.setup_options.options()

        def action(progress, check):
            def update(value, size, wording):
                check()
                progress(value, size, wording)
            new, errors, duplicates = import_photos(paths, draft.photos, update)
            check()
            if new:
                draft.photos.update(new)
                if had_preview:
                    prepare(draft, update, check)
                self.persist(draft, progress)
            return len(new), errors, duplicates

        def done(result):
            count, errors, duplicates = result
            if count:
                self.adopt(draft)
                self.show_preview(location) if had_preview else self.show_setup()
            text = f"Added {count:,} photo{'s' if count != 1 else ''}" if count else "No new photos added"
            if duplicates:
                text += f"  ·  {duplicates:,} duplicate{'s' if duplicates != 1 else ''}"
            if errors:
                text += f"  ·  {len(errors):,} could not be opened"
                self.status.setToolTip("\n".join(errors[:12]))
            else:
                self.status.setToolTip("")
            self.notice(text)

        self.start_job(action, done, "Reading photos")

    def review_dates(self):
        photos = sorted((photo for photo in self.project.photos.values() if photo.date_source == "file"),
                        key=lambda photo: (photo.name, photo.taken))
        if not photos:
            return
        entries = [f"{index}: {photo.name} · {photo.date:%Y-%m-%d %H:%M}" for index, photo in enumerate(photos, 1)]
        choice, accepted = QInputDialog.getItem(self, "Review capture dates", "Photo", entries, 0, False)
        if not accepted:
            return
        selected = photos[int(choice.partition(":")[0]) - 1]
        value, accepted = QInputDialog.getText(
            self, "Capture date", "Enter the original date and time as YYYY-MM-DD HH:MM.",
            text=selected.date.strftime("%Y-%m-%d %H:%M"),
        )
        if not accepted:
            return
        try:
            taken = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M")
        except ValueError:
            QMessageBox.warning(self, TITLE, "Enter a date and time such as 2026-09-03 14:05.")
            return
        draft = deepcopy(self.project)
        had_preview = self.pages.currentIndex() == 2
        if not had_preview:
            draft.settings = self.setup_options.options()
        draft.photos[selected.key].taken = taken.isoformat()
        draft.photos[selected.key].date_source = "manual"
        if had_preview:
            self.build_preview(draft, self.remember_position())
        else:
            self.commit(draft, self.show_setup)

    def generate_preview(self):
        draft = deepcopy(self.project)
        draft.settings = self.setup_options.options()
        self.build_preview(draft)

    def build_preview(self, draft, position=None):
        def action(progress, check):
            prepare(draft, progress, check)
            check()
            self.persist(draft, progress)
        self.start_job(action, lambda _: self.preview_ready(draft, position), "Preparing photos")

    def preview_ready(self, draft, position):
        self.adopt(draft)
        self.show_preview(position)

    def show_preview(self, remembered=None):
        self.stop_playback()
        self.timeline = Timeline(self.project)
        self.renderer = None
        self.preview.show_image(QImage())
        self.position = 0.0
        self.pages.setCurrentIndex(2)
        clips = self.timeline.clips
        self.preview_dates.setVisible(any(photo.date_source == "file" for photo in self.project.photos.values()))
        self.empty_preview.setVisible(not clips)
        self.preview.setVisible(bool(clips))
        self.scrubber.setEnabled(bool(clips))
        self.play.setEnabled(bool(clips))
        self.export_action.setEnabled(bool(clips))
        self.edit.setText("Edit this fade" if clips else "Edit sequence")
        if clips:
            crop = shared_crop(self.project, self.timeline.keys)
            width, height = output_size(crop, 1250, 730)
            cache_size = min(40, max(6, (72 * 1024**2) // (width * height * 3)))
            self.renderer = Renderer(self.project, (width, height), crop, cache_size=cache_size)
            if remembered is not None:
                first, second, mix = remembered
                clip = next((item for item in clips if item.first_group == first and item.second_group == second), None)
                if clip is None:
                    clip = next((item for item in clips if first is not None and item.first_group == first), None)
                if clip is None:
                    clip = next((item for item in clips if second is not None and item.second_group == second), clips[0])
                self.position = clip.start + mix * (clip.end - clip.start)
        with QSignalBlocker(self.scrubber):
            self.scrubber.setRange(0, round(self.timeline.duration * 1000))
            self.scrubber.setValue(round(self.position * 1000))
        questionable = [clip for clip in clips if clip.check]
        self.scrubber.set_markers([round((clip.start + clip.end) * 500) for clip in questionable])
        previous = self.checks.menu()
        if previous is not None:
            self.checks.setMenu(None)
            previous.deleteLater()
        menu = QMenu(self.checks)
        for clip in questionable:
            text = f"{clock(clip.start)}  {self.describe(clip)}"
            menu.addAction(text, lambda item=clip: self.scrubber.setValue(round((item.start + item.end) * 500)))
        self.checks.setText(f"Check alignment ({len(questionable)})")
        self.checks.setMenu(menu)
        self.checks.setVisible(bool(questionable))
        self.draw()
        self.update_toolbar()

    def describe(self, clip):
        grouping = self.project.settings.grouping
        left = group_title(clip.first_group, grouping) if clip.first_group else "Black"
        right = group_title(clip.second_group, grouping) if clip.second_group else "Black"
        return left if left == right else f"{left} → {right}"

    def remember_position(self):
        if self.timeline and self.timeline.clips:
            clip, mix = self.timeline.at(self.position)
            return clip.first_group, clip.second_group, mix
        return None

    def draw(self):
        self.preview_worker.request(self.renderer, self.position)
        if self.renderer is None:
            self.transition.setText("")
            self.play_time.setText("")
            return
        clip, _ = self.timeline.at(self.position)
        self.transition.setText(self.describe(clip))
        self.play_time.setText(f"{clock(self.position)} / {clock(self.timeline.duration)}")

    def show_preview_frame(self, renderer, frame):
        if renderer is self.renderer:
            self.preview.show_image(pixel_image(frame))

    def show_preview_error(self, renderer, message):
        if renderer is self.renderer:
            self.notice(f"Preview could not be rendered. {message}")

    def begin_scrub(self):
        self.resume_after_scrub = self.playback.isActive()
        self.stop_playback()

    def end_scrub(self):
        if self.resume_after_scrub:
            self.resume_after_scrub = False
            self.toggle_play()

    def seek(self, milliseconds):
        self.position = milliseconds / 1000
        if self.playback.isActive():
            self.started = time.perf_counter() - self.position
        self.draw()

    def toggle_play(self):
        if self.playback.isActive():
            self.stop_playback()
        else:
            if self.position >= self.timeline.duration:
                self.position = 0.0
            self.started = time.perf_counter() - self.position
            self.playback.start()
            self.play.setText("Pause")

    def stop_playback(self):
        self.playback.stop()
        if hasattr(self, "play"):
            self.play.setText("Play")

    def tick(self):
        position = time.perf_counter() - self.started
        if position >= self.timeline.duration:
            if self.project.settings.loop:
                position %= self.timeline.duration
                self.started = time.perf_counter() - position
            else:
                self.stop_playback()
                position = self.timeline.duration
        self.position = position
        with QSignalBlocker(self.scrubber):
            self.scrubber.setValue(round(position * 1000))
        self.draw()

    def change_video_settings(self):
        self.stop_playback()
        dialog = QDialog(self)
        dialog.setWindowTitle("Video settings")
        dialog.setMinimumWidth(465)
        layout = QVBoxLayout(dialog)
        panel = SettingsPanel()
        panel.set_options(self.project.settings)
        layout.addWidget(panel)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        settings = panel.options()
        if settings == self.project.settings:
            return
        draft = deepcopy(self.project)
        draft.settings = settings
        position = self.remember_position()
        if settings.grouping != self.project.settings.grouping:
            self.build_preview(draft)
        else:
            self.commit(draft, lambda: self.show_preview(position))

    def edit_alignment(self):
        self.stop_playback()
        clip = self.timeline.at(self.position)[0] if self.timeline.clips else None
        target, comparison = (clip.second_group or clip.first_group, clip.first_group) if clip is not None else (None, None)
        pair = None
        if clip and clip.first_group and clip.second_group and clip.first_group != clip.second_group:
            pair = (clip.first_group, clip.second_group)
        crop = self.renderer.crop if self.renderer else (0, 0, *basis_size(self.project.photos[self.project.reference]))
        editor = AlignmentEditor(self, self.project, crop, target, comparison, pair)
        position = self.remember_position()
        if editor.exec() == QDialog.DialogCode.Accepted:
            self.commit(editor.draft, lambda: self.show_preview(position))

    def commit(self, draft, callback):
        if draft.folder:
            try:
                save(draft, draft.folder)
            except (OSError, ValueError) as error:
                self.adopt(draft, dirty=True)
                callback()
                self.notice(f"Changes are open. Save project to retry. {error}")
                return
        self.adopt(draft)
        callback()

    def adopt(self, draft, dirty=None):
        self.project = draft
        self.dirty = not bool(draft.folder) if dirty is None else dirty

    @staticmethod
    def persist(draft, progress):
        if draft.folder:
            progress(0, 0, "Saving project photos and edits")
            save(draft, draft.folder)

    def pick_project_folder(self):
        default = self.project.folder.parent if self.project.folder else self.pictures_directory
        parent = QFileDialog.getExistingDirectory(self, "Choose where to save the project folder", str(default))
        if not parent:
            return None
        default_name = self.project.name if self.project.name != "Untitled project" else "My seasonal photos"
        name, accepted = QInputDialog.getText(self, "Project folder name", "Name", text=default_name)
        if not accepted:
            return None
        name = name.strip()
        device = re.fullmatch(r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])(\..*)?", name, re.I)
        if not name or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or device:
            QMessageBox.warning(self, TITLE, "Enter a valid Windows folder name.")
            return None
        destination = Path(parent) / name
        if destination.exists():
            QMessageBox.warning(self, TITLE, "Choose a project folder name that does not already exist.")
            return None
        return destination

    def save_requested(self, _checked=False, continuation=None, copy=False):
        destination = self.project.folder
        if copy or destination is None:
            destination = self.pick_project_folder()
        if destination is None:
            return
        draft = deepcopy(self.project)
        if self.pages.currentIndex() == 1:
            draft.settings = self.setup_options.options()
        draft.name = destination.name
        location = self.remember_position()

        def action(progress, _check):
            progress(0, 0, "Saving a copy of the photos")
            return save(draft, destination)

        def done(path):
            if not copy:
                self.adopt(draft, dirty=False)
                if self.pages.currentIndex() == 2:
                    self.show_preview(location)
            self.notice(f"{'Project copy' if copy else 'Project'} saved in {path.parent}")
            if continuation:
                continuation()

        self.start_job(action, done, "Saving project", can_cancel=False)

    def save_copy(self):
        self.save_requested(copy=True)

    def export_project_zip(self):
        self.stop_playback()
        folder = self.project.folder.parent if self.project.folder else self.last_directory
        name = self.project.name if self.project.photos else "Seasonal project"
        filename, _ = QFileDialog.getSaveFileName(
            self, "Share project with all photos", str(folder / (name + ".zip")), "Project ZIP (*.zip)")
        if not filename:
            return
        destination = Path(filename)
        if destination.suffix.lower() != ".zip":
            destination = destination.with_suffix(".zip")
        draft = deepcopy(self.project)
        if self.pages.currentIndex() == 1:
            draft.settings = self.setup_options.options()

        def done(path):
            self.notice(f"Project ZIP saved: {path}. On another computer, choose Open project and select this ZIP.")

        self.start_job(lambda progress, check: export_bundle(draft, destination, progress, check),
                       done, "Packing project ZIP")

    def before_leaving(self, continuation):
        if not self.dirty:
            continuation()
            return
        buttons = (QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                   QMessageBox.StandardButton.Cancel)
        answer = QMessageBox.question(self, TITLE, "Save this project before closing it?", buttons,
                                      QMessageBox.StandardButton.Save)
        if answer == QMessageBox.StandardButton.Save:
            self.save_requested(continuation=continuation)
        elif answer == QMessageBox.StandardButton.Discard:
            continuation()

    def open_project(self):
        initial = self.project.folder if self.project.folder else self.last_directory
        filename, _ = QFileDialog.getOpenFileName(self, "Open project", str(initial), PROJECT_FILTER)
        if not filename:
            return
        parent = None
        if Path(filename).suffix.lower() == ".zip":
            parent = QFileDialog.getExistingDirectory(
                self, "Choose where to unpack the project", str(self.pictures_directory))
            if not parent:
                return

        def open_selected():
            if parent is not None:
                self.start_job(lambda progress, check: import_bundle(filename, parent, progress, check),
                               self.project_loaded, "Unpacking project ZIP")
            else:
                self.start_job(lambda _progress, _check: load(Path(filename)), self.project_loaded, "Opening project",
                               can_cancel=False)

        self.before_leaving(open_selected)

    def project_loaded(self, project):
        self.adopt(project, dirty=False)
        if project.reference and project.scenes():
            self.show_preview()
            if project.alignment_version < ALIGNMENT_VERSION and any(
                not scene.skipped and needs_alignment_retry(project, scene.photo)
                for scene in project.scenes().values()
            ):
                self.build_preview(deepcopy(project))
        elif project.photos:
            self.show_setup()
        else:
            self.show_start()

    def export_video(self):
        self.stop_playback()
        options = ExportOptions(self)
        if options.exec() != QDialog.DialogCode.Accepted:
            return
        max_bytes = options.max_bytes()
        folder = self.project.folder if self.project.folder else self.last_directory
        name = self.project.name if self.project.folder else "Seasonal Photos"
        path, _ = QFileDialog.getSaveFileName(self, "Export MP4", str(folder / (name + ".mp4")), "MP4 video (*.mp4)")
        if not path:
            return
        destination = Path(path)
        if destination.suffix.lower() != ".mp4":
            destination = destination.with_suffix(".mp4")
        draft = deepcopy(self.project)

        def finished(saved):
            size_mb = saved.stat().st_size / 1_000_000
            self.notice(f"Exported {saved} ({size_mb:.2f} MB)")

        self.start_job(lambda progress, check: export(draft, destination, progress, check, max_bytes=max_bytes),
                       finished, "Preparing MP4 export")

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        elif self.dirty:
            event.ignore()

            def close_saved():
                self.dirty = False
                self.close()

            self.before_leaving(close_saved)
        else:
            self.preview_worker.shutdown()
            event.accept()


def main():
    application = QApplication(sys.argv)
    application.setApplicationName(TITLE)
    application.setStyle("Fusion")
    application.setStyleSheet(STYLE)
    window = Window()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
