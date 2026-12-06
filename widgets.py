# SPDX-License-Identifier: GPL-3.0-only
"""The video player, settings, and alignment editor."""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from functools import lru_cache
import calendar

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QSignalBlocker, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QProgressDialog, QPushButton, QSlider, QStyle, QVBoxLayout, QWidget,
)

from alignment import basis_size, photo_geometry
from landmarks import (
    Tracker, displayed_position, fit_landmarks, marker_on_reference,
    reference_crop, reference_size, source_position, visible_landmarks,
)
from project import Adjustment, GROUPINGS, Landmark, Project, Scene, Settings, group_photos, group_title, image_at, transition_key
from video import aligned_image, output_size

STYLE = """
QWidget { background:#22252a; color:#f1f2f3; font-family:"Segoe UI"; font-size:14px; }
QMainWindow, QDialog { background:#22252a; }
QLabel[role="heading"] { font-size:29px; font-weight:650; }
QLabel[role="subtitle"] { font-size:16px; color:#d4d9df; }
QLabel[role="muted"] { color:#b5bec8; }
QLabel[role="attention"] { color:#f8c583; }
QFrame#videoInclusion { background:#2e3b4a; border:1px solid #536981; border-radius:6px; }
QFrame#videoInclusion QCheckBox { background:transparent; font-weight:650; }
QFrame#top, QFrame#progressBar { background:#282c32; border-bottom:1px solid #3d444e; }
QFrame#top QLabel, QFrame#progressBar QLabel { background:transparent; }
QFrame#drop { border:2px dashed #566477; border-radius:12px; background:#292d34; }
QFrame#drop QLabel { background:transparent; }
QPushButton, QToolButton {
    padding:7px 13px; min-height:19px; border:1px solid #46505d;
    border-radius:6px; background:#31363e;
}
QPushButton:hover, QToolButton:hover { background:#3d4652; }
QPushButton:pressed, QToolButton:pressed { background:#242930; }
QPushButton[primary="true"] { background:#b6d1f5; color:#14263c; border-color:#b6d1f5; font-weight:650; }
QPushButton[primary="true"]:hover { background:#d0e3fc; }
QPushButton:disabled, QToolButton:disabled { color:#818993; background:#272a30; border-color:#363b43; }
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
    background:#2e333b; border:1px solid #485362; border-radius:5px; padding:6px;
}
QComboBox QAbstractItemView { background:#2e333b; selection-background-color:#425a75; }
QMenu { background:#2e333b; border:1px solid #485362; }
QMenu::item { padding:6px 18px; }
QMenu::item:selected { background:#425a75; }
QCheckBox { spacing:7px; }
QSlider::groove:horizontal { height:4px; border-radius:2px; background:#565e6a; }
QSlider::sub-page:horizontal { background:#b6d1f5; border-radius:2px; }
QSlider::handle:horizontal { background:#b6d1f5; width:12px; margin:-5px 0; border-radius:6px; }
QListWidget { background:#282c32; border:1px solid #3b444f; border-radius:6px; padding:3px; }
QListWidget::item { padding:4px; border-radius:4px; }
QListWidget::item:selected { background:#415a77; }
QProgressBar { border:0; background:#414854; border-radius:3px; max-height:7px; }
QProgressBar::chunk { background:#aacaf1; border-radius:3px; }
"""


def label(text="", role="") -> QLabel:
    result = QLabel(text)
    result.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        result.setProperty("role", role)
    return result


def button(text, primary=False) -> QPushButton:
    result = QPushButton(text)
    if primary:
        result.setProperty("primary", True)
    return result


def clock(seconds):
    minutes, remainder = divmod(int(seconds + 0.001), 60)
    return f"{minutes}:{remainder:02}"


def pixel_image(array) -> QImage:
    height, width = array.shape[:2]
    return QImage(array.data, width, height, array.strides[0], QImage.Format.Format_RGB888).copy()


class FrameView(QWidget):
    moved = Signal(float, float)

    def __init__(self, interactive=False):
        super().__init__()
        self.image = QImage()
        self.surface = QRectF()
        self.latest = None
        self.interactive = interactive
        self.setMinimumSize(280, 210)
        self.setAccessibleName("Photo alignment overlay" if interactive else "Video preview")
        if interactive:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def show_image(self, image):
        self.image = image
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#141619"))
        if self.image.isNull():
            self.surface = QRectF()
            return
        fit = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        self.surface = QRectF((self.width() - fit.width()) / 2, (self.height() - fit.height()) / 2,
                              fit.width(), fit.height())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(self.surface, self.image)

    def mousePressEvent(self, event):
        if self.interactive and event.button() == Qt.MouseButton.LeftButton and self.surface.contains(event.position()):
            self.latest = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.latest is not None and self.surface.width() and self.surface.height():
            delta = event.position() - self.latest
            self.latest = event.position()
            self.moved.emit(delta.x() / self.surface.width(), delta.y() / self.surface.height())

    def mouseReleaseEvent(self, event):
        if self.latest is not None:
            self.latest = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class TimelineSlider(QSlider):
    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.markers: list[int] = []
        self.setAccessibleName("Video timeline")
        self.setMinimumHeight(26)

    def set_markers(self, positions):
        self.markers = positions
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.maximum():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#f8c583"))
        for position in self.markers:
            x = 6 + (self.width() - 12) * position / self.maximum()
            painter.drawEllipse(QPointF(x, self.height() - 4), 2.5, 2.5)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() and self.width() > 12:
            self.setSliderDown(True)
            self.seek_pointer(event)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.seek_pointer(event)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.seek_pointer(event)
            self.setSliderDown(False)
        else:
            super().mouseReleaseEvent(event)

    def seek_pointer(self, event):
        span = self.width() - 12
        position = min(span, max(0, round(event.position().x()) - 6))
        self.setValue(QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), position, span,
                                                     self.invertedAppearance()))
        event.accept()


class ExportOptions(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Export MP4")
        self.setMinimumWidth(410)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItems(["High quality", "Limit file size"])
        form.addRow("Export mode", self.mode)
        self.limit = QDoubleSpinBox()
        self.limit.setDecimals(2)
        self.limit.setRange(.01, 1_000_000)
        self.limit.setValue(19.9)
        self.limit.setSuffix(" MB")
        self.limit.setAccessibleName("Maximum file size in MB")
        self.limit.setEnabled(False)
        self.mode.currentIndexChanged.connect(lambda index: self.limit.setEnabled(index == 1))
        form.addRow("Maximum file size", self.limit)
        layout.addLayout(form)
        hint = label("Smaller limits can reduce image quality or resolution.", "muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        choose = buttons.button(QDialogButtonBox.StandardButton.Ok)
        choose.setText("Choose file…")
        choose.setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def max_bytes(self):
        return round(self.limit.value() * 1_000_000) if self.mode.currentIndex() == 1 else None


class SettingsPanel(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setVerticalSpacing(11)
        self.grouping = QComboBox()
        self.grouping.addItems(GROUPINGS)
        form.addRow("Group by", self.grouping)
        self.fade = QDoubleSpinBox()
        self.fade.setDecimals(2)
        self.fade.setRange(0.25, 30)
        self.fade.setSingleStep(0.25)
        self.fade.setSuffix(" sec")
        form.addRow("Fade between photos", self.fade)
        self.hold = QDoubleSpinBox()
        self.hold.setDecimals(2)
        self.hold.setRange(0, 60)
        self.hold.setSingleStep(0.25)
        self.hold.setSuffix(" sec")
        form.addRow("Hold each photo", self.hold)
        self.day, self.month, self.year = (QCheckBox(name) for name in ("Day", "Month", "Year"))
        fields = QHBoxLayout()
        for item in (self.day, self.month, self.year):
            fields.addWidget(item)
        fields.addStretch()
        form.addRow("Date label", fields)
        self.sample = label("", "muted")
        form.addRow("", self.sample)
        self.ending = QComboBox()
        self.ending.addItems(("Hold on the last photo", "Fade back to the first photo"))
        form.addRow("Ending", self.ending)
        self.fade_in = QCheckBox("Fade in from black")
        self.fade_out = QCheckBox("Fade out to black")
        form.addRow("", self.fade_in)
        form.addRow("", self.fade_out)
        layout.addLayout(form)
        for widget in (self.grouping, self.ending):
            widget.currentIndexChanged.connect(self.update_form)
        for widget in (self.day, self.month, self.year):
            widget.toggled.connect(self.update_form)
        self.set_options(Settings())

    def update_form(self):
        looping = self.ending.currentIndex() == 1
        self.fade_in.setEnabled(not looping)
        self.fade_out.setEnabled(not looping)
        fields = [value for item, value in ((self.day, "09"), (self.month, "September"), (self.year, "2026"))
                  if item.isChecked()]
        self.sample.setText("    ".join(fields) if fields else "Date label off")
        self.changed.emit()

    def set_options(self, settings: Settings):
        widgets = (self.grouping, self.fade, self.hold, self.day, self.month, self.year, self.ending,
                   self.fade_in, self.fade_out)
        blockers = [QSignalBlocker(widget) for widget in widgets]
        self.grouping.setCurrentText(settings.grouping)
        self.fade.setValue(settings.fade)
        self.hold.setValue(settings.hold)
        self.day.setChecked(settings.day)
        self.month.setChecked(settings.month)
        self.year.setChecked(settings.year)
        self.fade_in.setChecked(settings.fade_in)
        self.fade_out.setChecked(settings.fade_out)
        self.ending.setCurrentIndex(int(settings.loop))
        del blockers
        self.update_form()

    def options(self) -> Settings:
        return Settings(
            self.grouping.currentText(), self.fade.value(), self.day.isChecked(), self.month.isChecked(),
            self.year.isChecked(), self.fade_in.isChecked(), self.fade_out.isChecked(),
            self.ending.currentIndex() == 1, self.hold.value(),
        )


class AlignmentEditor(QDialog):
    def __init__(self, parent, project: Project, crop, group=None, compare=None, fade_pair=None):
        super().__init__(parent)
        self.setWindowTitle("Edit alignment")
        self.resize(980, 735)
        self.draft = deepcopy(project)
        self.groups = group_photos(self.draft)
        self.group = None
        self.crop = crop
        self.size = output_size(crop, 940, 430)
        self.read_photo = lru_cache(maxsize=12)(self._photo_pixels)
        self.read_compare = lru_cache(maxsize=6)(self._compare_pixels)
        self.refresh = QTimer(self)
        self.refresh.setInterval(22)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.draw)
        self.icons = QTimer(self)
        self.icons.setInterval(18)
        self.icons.timeout.connect(self.fill_icons)
        self.icon_queue = []
        self.fade_key = transition_key(*fade_pair) if fade_pair else None

        root = QVBoxLayout(self)
        choices = QHBoxLayout()
        self.target = QComboBox()
        for index, key in enumerate(self.groups):
            self.target.addItem(group_title(key, self.draft.settings.grouping), key)
            if key == group:
                self.target.setCurrentIndex(index)
        choices.addWidget(label("Edit"))
        choices.addWidget(self.target, 1)
        self.compare = QComboBox()
        choices.addWidget(label("Compare with"))
        choices.addWidget(self.compare, 1)
        inclusion = QFrame()
        inclusion.setObjectName("videoInclusion")
        inclusion_row = QHBoxLayout(inclusion)
        inclusion_row.setContentsMargins(10, 6, 10, 6)
        self.include = QCheckBox("Include in video")
        self.include.setToolTip("Include the selected photo for this date group in the video")
        inclusion_row.addWidget(self.include)
        choices.addWidget(inclusion)
        root.addLayout(choices)
        self.overlay = FrameView(interactive=True)
        root.addWidget(self.overlay, 1)
        scrub = QHBoxLayout()
        scrub.addWidget(label("Comparison", "muted"))
        self.mix = QSlider(Qt.Orientation.Horizontal)
        self.mix.setRange(0, 100)
        self.mix.setValue(50)
        self.mix.setAccessibleName("Amount of the photo being edited in the overlay")
        scrub.addWidget(self.mix, 1)
        scrub.addWidget(label("Edited shot", "muted"))
        root.addLayout(scrub)
        controls = QHBoxLayout()
        self.values = {}
        for name, title, low, high, step in (
            ("x", "Horizontal", -900, 900, 1), ("y", "Vertical", -900, 900, 1),
            ("rotation", "Rotation", -180, 180, 0.2), ("scale", "Scale", 0.25, 4, 0.01),
        ):
            spin = QDoubleSpinBox()
            spin.setRange(low, high)
            spin.setSingleStep(step)
            spin.setDecimals(2)
            spin.setAccessibleName(title)
            self.values[name] = spin
            controls.addWidget(label(title))
            controls.addWidget(spin)
            spin.valueChanged.connect(self.update_adjustment)
        self.reset = button("Reset alignment")
        controls.addWidget(self.reset)
        root.addLayout(controls)
        shot_row = QHBoxLayout()
        shot_row.addWidget(label("Photos in this group", "muted"))
        self.visits = QComboBox()
        shot_row.addWidget(self.visits)
        shot_row.addStretch()
        root.addLayout(shot_row)

        self.photos = QListWidget()
        self.photos.setAccessibleName("Alternative photos")
        self.photos.setViewMode(QListWidget.ViewMode.IconMode)
        self.photos.setFlow(QListWidget.Flow.LeftToRight)
        self.photos.setWrapping(False)
        self.photos.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.photos.setIconSize(QSize(96, 54))
        self.photos.setGridSize(QSize(138, 88))
        self.photos.setMaximumHeight(110)
        self.photos.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.photos.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        root.addWidget(self.photos)
        if self.fade_key:
            timing = QHBoxLayout()
            names = [group_title(key, project.settings.grouping) for key in fade_pair]
            timing.addWidget(label(" → ".join(names)))
            self.override_fade = QCheckBox("Custom fade length")
            self.override_fade.setChecked(self.fade_key in self.draft.fades())
            timing.addWidget(self.override_fade)
            self.fade_length = QDoubleSpinBox()
            self.fade_length.setRange(0.25, 30)
            self.fade_length.setDecimals(2)
            self.fade_length.setSingleStep(0.25)
            self.fade_length.setSuffix(" sec")
            self.fade_length.setValue(self.draft.fades().get(self.fade_key, self.draft.settings.fade))
            self.fade_length.setEnabled(self.override_fade.isChecked())
            self.override_fade.toggled.connect(self.fade_length.setEnabled)
            timing.addWidget(self.fade_length)
            timing.addStretch()
            root.addLayout(timing)
        marker_row = QHBoxLayout()
        self.markers = button("Alignment markers…", primary=True)
        self.markers.clicked.connect(self.edit_markers)
        marker_row.addWidget(self.markers)
        self.marker_help = label("", "muted")
        self.marker_help.setWordWrap(True)
        marker_row.addWidget(self.marker_help, 1)
        self.warp_button = button("Perspective and local warp…")
        self.warp_button.clicked.connect(self.edit_warp)
        marker_row.addWidget(self.warp_button)
        self.edge_button = button("Align an edge…")
        self.edge_button.setToolTip("Mark the same physical edge in two photos to make a local correction.")
        self.edge_button.clicked.connect(self.edit_edge)
        marker_row.addWidget(self.edge_button)
        root.addLayout(marker_row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.button(QDialogButtonBox.StandardButton.Apply)
        apply.setText("Apply changes")
        apply.setProperty("primary", True)
        apply.clicked.connect(self.apply_changes)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.target.currentIndexChanged.connect(self.change_group)
        self.compare.currentIndexChanged.connect(self.queue_draw)
        self.compare.currentIndexChanged.connect(self.update_edge_action)
        self.mix.valueChanged.connect(self.queue_draw)
        self.visits.currentIndexChanged.connect(self.populate)
        self.include.toggled.connect(self.toggle_include)
        self.photos.currentItemChanged.connect(self.select_photo)
        self.overlay.moved.connect(self.drag_photo)
        self.reset.clicked.connect(self.reset_alignment)
        self.change_group(compare=compare)

    def apply_changes(self):
        if self.fade_key:
            if self.override_fade.isChecked():
                self.draft.fades()[self.fade_key] = self.fade_length.value()
            else:
                self.draft.fades().pop(self.fade_key, None)
        self.accept()

    def edit_markers(self):
        comparison = self.draft.scenes().get(self.compare.currentData())
        reference = comparison.photo if comparison and not comparison.skipped else None
        editor = LandmarkEditor(self, self.draft, self.scene().photo, reference)
        if editor.exec() == QDialog.DialogCode.Accepted:
            self.draft = editor.draft
            self.read_compare.cache_clear()
            self.show_adjustment()
            self.queue_draw()

    def edit_warp(self):
        from warp_editor import WarpEditor

        key = self.scene().photo
        dialog = WarpEditor(self, self.draft, key, self.comparison_photo(),
                            self.target.currentText(), self.compare.currentText())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.use_warp(key, dialog.warp)

    def edit_edge(self):
        from edge_editor import EdgeEditor

        key = self.scene().photo
        dialog = EdgeEditor(self, self.draft, key, self.comparison_photo(),
                            self.target.currentText(), self.compare.currentText())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.use_warp(key, dialog.warp)

    def use_warp(self, key, warp):
        if warp.corners or warp.pins:
            self.draft.warps[key] = warp
        else:
            self.draft.warps.pop(key, None)
        self.read_compare.cache_clear()
        self.queue_draw()

    def comparison_photo(self):
        group = self.compare.currentData()
        return self.draft.scenes()[group].photo if group else self.draft.reference

    def update_edge_action(self):
        self.edge_button.setEnabled(self.scene().photo != self.comparison_photo())

    def scene(self):
        return self.draft.scenes()[self.group]

    def change_group(self, _index=0, compare=None):
        self.group = self.target.currentData()
        scenes = self.draft.scenes()
        entries = self.groups[self.group]
        if self.group not in scenes:
            first = min(entries, key=lambda photo: self.draft.alignments[photo.key].score)
            scenes[self.group] = Scene(first.key, fixed=True)
        with QSignalBlocker(self.include):
            self.include.setChecked(not self.scene().skipped)
        with QSignalBlocker(self.compare):
            keys = list(self.groups)
            index = keys.index(self.group)
            neighbors = [key for key in keys[max(0, index - 1):index + 2] if key != self.group and
                         key in scenes and not scenes[key].skipped]
            other_keys = [key for key in keys if key in scenes and key not in neighbors and key != self.group
                          and not scenes[key].skipped]
            self.compare.clear()
            for key in neighbors:
                self.compare.addItem(group_title(key, self.draft.settings.grouping), key)
            self.compare.addItem("Project reference", "")
            for key in other_keys:
                self.compare.addItem(group_title(key, self.draft.settings.grouping), key)
            if compare in neighbors or compare in other_keys:
                self.compare.setCurrentIndex(self.compare.findData(compare))
        with QSignalBlocker(self.visits):
            self.visits.clear()
            self.visits.addItem("All visits", None)
            buckets = []
            previous = None
            for photo in entries:
                if previous is None or photo.date - previous > timedelta(hours=2):
                    buckets.append([photo.date, []])
                buckets[-1][1].append(photo.key)
                previous = photo.date
            for date, photos in buckets:
                self.visits.addItem(f"{date.day} {date:%b · %H:%M}", photos)
            self.visits.setVisible(len(buckets) > 1)
        self.populate()
        self.update_marker_action()
        self.update_edge_action()
        self.show_adjustment()
        self.queue_draw()

    def populate(self, *_args):
        with QSignalBlocker(self.photos):
            self.photos.clear()
            self.icon_queue = []
            subset = self.visits.currentData()
            for photo in self.groups[self.group]:
                if subset is not None and photo.key not in subset:
                    continue
                item = QListWidgetItem(f"{photo.date.day} {calendar.month_abbr[photo.date.month]} · {photo.date:%H:%M:%S}")
                item.setToolTip(photo.name)
                item.setData(Qt.ItemDataRole.UserRole, photo.key)
                self.photos.addItem(item)
                self.icon_queue.append((item, photo))
                if photo.key == self.scene().photo:
                    self.photos.setCurrentItem(item)
            if self.photos.currentItem():
                self.photos.scrollToItem(self.photos.currentItem())
        self.icons.start()

    def fill_icons(self):
        for _ in range(min(4, len(self.icon_queue))):
            item, photo = self.icon_queue.pop(0)
            try:
                preview = np.asarray(image_at(photo, 130))
                item.setIcon(QIcon(QPixmap.fromImage(pixel_image(preview))))
            except (OSError, ValueError):
                continue
        if not self.icon_queue:
            self.icons.stop()

    def show_adjustment(self):
        adjustment = self.draft.adjustments.get(self.scene().photo, Adjustment())
        for name, widget in self.values.items():
            with QSignalBlocker(widget):
                widget.setValue(getattr(adjustment, name))

    def select_photo(self, current, _previous):
        if current is not None:
            self.scene().photo = current.data(Qt.ItemDataRole.UserRole)
            self.scene().fixed = True
            self.update_edge_action()
            self.show_adjustment()
            self.queue_draw()

    def toggle_include(self, checked):
        self.scene().skipped = not checked
        self.scene().fixed = True
        self.update_marker_action()

    def update_marker_action(self):
        enough_photos = sum(not scene.skipped for scene in self.draft.scenes().values()) >= 2
        included = not self.scene().skipped
        self.markers.setEnabled(enough_photos and included)
        if not included:
            self.marker_help.setText("Include this photo to align it with another photo in the video.")
        elif not enough_photos:
            self.marker_help.setText("Include at least two photos to use alignment markers.")
        else:
            self.marker_help.setText("Mark the same landmarks on two photos to line them up.")

    def update_adjustment(self):
        self.draft.adjustments[self.scene().photo] = Adjustment(**{key: input.value() for key, input in self.values.items()})
        self.read_compare.cache_clear()
        self.queue_draw()

    def drag_photo(self, horizontal, vertical):
        for name, delta in (("x", horizontal * self.crop[2]), ("y", vertical * self.crop[3])):
            widget = self.values[name]
            with QSignalBlocker(widget):
                widget.setValue(widget.value() + delta)
        self.update_adjustment()

    def reset_alignment(self):
        self.draft.adjustments.pop(self.scene().photo, None)
        self.draft.warps.pop(self.scene().photo, None)
        self.read_compare.cache_clear()
        self.show_adjustment()
        self.queue_draw()

    def queue_draw(self, *_args):
        if not self.refresh.isActive():
            self.refresh.start()

    def _photo_pixels(self, key):
        return image_at(self.draft.photos[key], max(self.size) * 2)

    def _compare_pixels(self, key):
        return aligned_image(self.draft, key, self.crop, self.size, image=self.read_photo(key))

    def draw(self):
        current = self.scene().photo
        first = self.read_compare(self.comparison_photo())
        second = aligned_image(self.draft, current, self.crop, self.size, image=self.read_photo(current))
        mix = self.mix.value() / 100
        self.overlay.show_image(pixel_image(cv2.addWeighted(first, 1 - mix, second, mix, 0)))


class MarkerView(FrameView):
    picked = Signal(float, float)
    nudged = Signal(int, int)
    marker_selected = Signal(int)

    def __init__(self):
        super().__init__()
        self.marks = []
        self.original = None
        self.mapping = None
        self.canvas_size = (1, 1)
        self.source_size = (1, 1)
        self.cursor_point = None
        self.magnify = True
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_original(self, photo):
        self.original = np.asarray(photo)

    def set_mapping(self, project, photo, canvas_size):
        self.canvas_size = canvas_size
        self.source_size = basis_size(project.photos[photo])
        self.mapping = photo_geometry(project, photo)

    def show_magnifier(self, enabled):
        self.magnify = enabled
        self.update()

    def mouseMoveEvent(self, event):
        self.cursor_point = event.position() if self.surface.contains(event.position()) else None
        self.update()

    def leaveEvent(self, event):
        self.cursor_point = None
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        arrows = {
            Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
        }
        if event.key() in arrows:
            self.nudged.emit(*arrows[event.key()])
            event.accept()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.surface.contains(event.position()):
            self.setFocus()
            location = event.position() - self.surface.topLeft()
            for number, x, y, _selected in reversed(self.marks):
                marker = QPointF(x * self.surface.width(), y * self.surface.height())
                if (location - marker).manhattanLength() <= 8:
                    self.marker_selected.emit(number - 1)
                    event.accept()
                    return
            self.picked.emit(location.x() / self.surface.width(), location.y() / self.surface.height())
            event.accept()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.surface.isEmpty():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for number, x, y, selected in self.marks:
            if 0 <= x <= 1 and 0 <= y <= 1:
                point = self.surface.topLeft() + QPointF(x * self.surface.width(), y * self.surface.height())
                painter.setPen(QPen(QColor("#b6d1f5" if selected else "#f8c583"), 2))
                painter.setBrush(QColor("#13171c"))
                painter.drawEllipse(point, 7, 7)
                painter.drawText(point + QPointF(11, -7), str(number))
        if self.magnify and self.cursor_point is not None and self.mapping is not None:
            self.paint_magnifier(painter)

    def paint_magnifier(self, painter):
        radius = 59
        cursor = self.cursor_point
        if not self.surface.contains(cursor):
            return
        center = QPointF(
            min(max(cursor.x(), radius + 3), self.width() - radius - 3),
            min(max(cursor.y(), radius + 3), self.height() - radius - 3),
        )
        relative = cursor - self.surface.topLeft()
        zoom_x = 4 * self.surface.width() / self.canvas_size[0]
        zoom_y = 4 * self.surface.height() / self.canvas_size[1]
        crop = ((4 * relative.x() - radius) / zoom_x, (4 * relative.y() - radius) / zoom_y,
                2 * radius / zoom_x, 2 * radius / zoom_y)
        pixels = self.mapping.render(self.original, self.source_size, crop, (2 * radius, 2 * radius))
        circle = QPainterPath()
        circle.addEllipse(center, radius, radius)
        painter.save()
        painter.setClipPath(circle)
        painter.drawImage(circle.boundingRect(), pixel_image(pixels))
        painter.restore()
        painter.setPen(QPen(QColor("#f1f2f3"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, radius, radius)
        for color, width in (("#141619", 3), ("#f1f2f3", 1)):
            painter.setPen(QPen(QColor(color), width))
            for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                painter.drawLine(center + QPointF(3 * x, 3 * y), center + QPointF(13 * x, 13 * y))


class LandmarkEditor(QDialog):
    def __init__(self, parent, project: Project, photo: str, reference: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Alignment markers")
        self.resize(1120, 665)
        self.draft = deepcopy(project)
        self.photo = photo
        self.crop = reference_crop(project)
        self.size = reference_size(project)
        self.review = set()
        scenes = self.draft.scenes()
        self.photo_labels = {
            scenes[group].photo: group_title(group, project.settings.grouping)
            for group in group_photos(self.draft) if group in scenes and not scenes[group].skipped
        }
        keys = list(self.photo_labels)
        current = keys.index(photo)
        if reference not in self.photo_labels or reference == photo:
            reference = keys[current - 1 if current > 0 else 1]

        layout = QVBoxLayout(self)
        instruction = label("Click the reference to add a marker, then click its match on the photo. Click a marker to select it and use the arrow keys to move it by one pixel.", "muted")
        instruction.setWordWrap(True)
        layout.addWidget(instruction)
        views = QHBoxLayout()
        self.reference = MarkerView()
        self.reference.setAccessibleName("Landmarks on the selected reference photo")
        self.current = MarkerView()
        self.current.setAccessibleName("Landmark matches on the selected photo")
        self.photo_picker = QComboBox()
        self.photo_picker.setAccessibleName("Photo to review")
        self.reference_picker = QComboBox()
        self.reference_picker.setAccessibleName("Marker reference photo")
        for key, name in self.photo_labels.items():
            self.photo_picker.addItem(name, key)
            self.reference_picker.addItem(name, key)
        self.photo_picker.setCurrentIndex(current)
        self.reference_picker.setCurrentIndex(self.reference_picker.findData(reference))
        for picker in (self.photo_picker, self.reference_picker):
            picker.setMinimumContentsLength(19)
            picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for heading, picker, view in (
            ("Reference", self.reference_picker, self.reference), ("Photo to review", self.photo_picker, self.current),
        ):
            column = QVBoxLayout()
            heading_row = QHBoxLayout()
            heading_row.addWidget(label(heading))
            heading_row.addWidget(picker, 1)
            column.addLayout(heading_row)
            column.addWidget(view, 1)
            views.addLayout(column, 1)
        layout.addLayout(views, 1)
        self.reference.picked.connect(self.add_marker)
        self.current.picked.connect(self.place_marker)
        self.reference.nudged.connect(lambda x, y: self.nudge_marker(x, y, reference=True))
        self.current.nudged.connect(self.nudge_marker)
        self.reference_pixels = self.load_source(self.reference, self.reference_key())
        self.pixels = self.load_source(self.current, self.photo)

        row = QHBoxLayout()
        self.selected = QComboBox()
        self.selected.setAccessibleName("Selected alignment marker")
        self.selected.setMinimumWidth(190)
        self.selected.currentIndexChanged.connect(self.draw_marks)
        self.reference.marker_selected.connect(self.selected.setCurrentIndex)
        self.current.marker_selected.connect(self.selected.setCurrentIndex)
        row.addWidget(self.selected)
        self.remove = button("Remove marker")
        self.remove.clicked.connect(self.remove_marker)
        row.addWidget(self.remove)
        self.place_on_reference = QCheckBox("Place selected on reference")
        row.addWidget(self.place_on_reference)
        self.hidden = QCheckBox("Not visible in this photo")
        self.hidden.toggled.connect(self.toggle_hidden)
        row.addWidget(self.hidden)
        row.addStretch()
        self.magnifier = QCheckBox("Magnifier (4×)")
        self.magnifier.setChecked(True)
        self.magnifier.toggled.connect(self.reference.show_magnifier)
        self.magnifier.toggled.connect(self.current.show_magnifier)
        row.addWidget(self.magnifier)
        layout.addLayout(row)

        review_row = QHBoxLayout()
        self.next = button("Next photo")
        self.next.clicked.connect(self.next_photo)
        review_row.addWidget(self.next)
        self.sequence = button("Track and align sequence")
        self.sequence.clicked.connect(self.track_sequence)
        review_row.addWidget(self.sequence)
        review_row.addStretch()
        self.find = button("Find matches")
        self.find.clicked.connect(self.find_matches)
        review_row.addWidget(self.find)
        self.align = button("Apply alignment")
        self.align.clicked.connect(self.align_current)
        review_row.addWidget(self.align)
        self.apply_next = button("Apply and next", primary=True)
        self.apply_next.setToolTip("Use the photo you approved as the next reference")
        self.apply_next.clicked.connect(self.align_next)
        review_row.addWidget(self.apply_next)
        layout.addLayout(review_row)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.photo_picker.currentIndexChanged.connect(self.change_photo)
        self.reference_picker.currentIndexChanged.connect(self.change_reference)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.button(QDialogButtonBox.StandardButton.Apply)
        apply.setText("Use markers")
        apply.setProperty("primary", True)
        apply.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def reference_key(self):
        return self.reference_picker.currentData()

    def load_source(self, view, key):
        original = image_at(self.draft.photos[key])
        view.set_original(original)
        original.thumbnail((max(self.size) * 2,) * 2)
        return original

    def change_reference(self, _index=None):
        key = self.reference_key()
        self.draft.landmark_reference = key
        self.reference_pixels = self.load_source(self.reference, key)
        self.show_pair_status()
        self.refresh()

    def change_photo(self):
        self.photo = self.photo_picker.currentData()
        self.pixels = self.load_source(self.current, self.photo)
        self.show_pair_status()
        self.refresh()

    def show_pair_status(self):
        if self.photo == self.reference_key():
            self.status.setText("Choose a different photo to review.")
        else:
            self.status.setText("Check the marker matches for this photo." if self.photo in self.review else "")

    def next_review_index(self):
        index = self.photo_picker.currentIndex() + 1
        if self.photo_picker.itemData(index) == self.reference_key():
            index += 1
        return index

    def next_photo(self):
        index = self.next_review_index()
        if index < self.photo_picker.count():
            self.photo_picker.setCurrentIndex(index)

    def align_next(self):
        next_index = self.photo_picker.currentIndex() + 1
        if next_index >= self.photo_picker.count() or not self.align_current():
            return
        approved = self.photo
        with QSignalBlocker(self.reference_picker):
            self.reference_picker.setCurrentIndex(self.reference_picker.findData(approved))
        self.reference.original = self.current.original
        self.reference_pixels = self.pixels
        self.photo_picker.setCurrentIndex(next_index)
        self.status.setText(f"{self.photo_labels[approved]} is now the reference. Find or place matches on the next photo.")

    def update_review_labels(self):
        with QSignalBlocker(self.photo_picker):
            for index in range(self.photo_picker.count()):
                key = self.photo_picker.itemData(index)
                suffix = " · Check markers" if key in self.review else ""
                self.photo_picker.setItemText(index, self.photo_labels[key] + suffix)

    def refresh(self, selection=None):
        current = self.selected.currentIndex() if selection is None else selection
        available = bool(self.draft.landmarks)
        reference = self.reference_key()
        different = self.photo != reference
        with QSignalBlocker(self.selected):
            self.selected.clear()
            for number, marker in enumerate(self.draft.landmarks, 1):
                state = "needs a match"
                if self.photo in marker.hidden:
                    state = "not visible"
                elif marker_on_reference(self.draft, marker, reference) is None:
                    state = "no reference point"
                elif self.photo in marker.observations:
                    state = "matched"
                self.selected.addItem(f"Marker {number} · {state}")
            if available:
                self.selected.setCurrentIndex(min(max(0, current), len(self.draft.landmarks) - 1))
        for control in (self.remove, self.sequence, self.place_on_reference, self.hidden):
            control.setEnabled(available)
        self.find.setEnabled(available and different)
        self.align.setEnabled(available and different)
        can_advance = self.photo_picker.currentIndex() + 1 < self.photo_picker.count()
        self.next.setEnabled(self.next_review_index() < self.photo_picker.count())
        self.apply_next.setEnabled(available and different and can_advance)
        if not available:
            self.place_on_reference.setChecked(False)
        shown = aligned_image(self.draft, reference, self.crop, self.size, image=self.reference_pixels)
        self.reference.set_mapping(self.draft, reference, self.size)
        self.reference.show_image(pixel_image(shown))
        shown = aligned_image(self.draft, self.photo, self.crop, self.size, image=self.pixels)
        self.current.set_mapping(self.draft, self.photo, self.size)
        self.current.show_image(pixel_image(shown))
        self.draw_marks()

    def selected_marker(self):
        index = self.selected.currentIndex()
        return self.draft.landmarks[index] if 0 <= index < len(self.draft.landmarks) else None

    def draw_marks(self, *_args):
        active = self.selected.currentIndex()
        marker = self.selected_marker()
        with QSignalBlocker(self.hidden):
            self.hidden.setChecked(marker is not None and self.photo in marker.hidden)
        width, height = self.size
        self.reference.marks = []
        self.current.marks = []
        for index, marker in enumerate(self.draft.landmarks):
            reference_point = marker_on_reference(self.draft, marker, self.reference_key())
            if reference_point is not None:
                x, y = reference_point
                self.reference.marks.append((index + 1, x / width, y / height, index == active))
            if self.photo in marker.observations and self.photo not in marker.hidden:
                x, y = displayed_position(self.draft, self.photo, marker.observations[self.photo])
                self.current.marks.append((index + 1, x / width, y / height, index == active))
        self.reference.update()
        self.current.update()

    def add_marker(self, x, y):
        key = self.reference_key()
        frame_point = (x * self.size[0], y * self.size[1])
        point = source_position(self.draft, key, frame_point)
        if point is None:
            self.status.setText("Choose a point inside the reference photo.")
            return
        marker = self.selected_marker()
        if self.place_on_reference.isChecked() and marker is not None:
            self.set_marker_position(marker, key, point, reference=True)
            self.refresh()
        else:
            self.draft.landmarks.append(Landmark(*frame_point, observations={key: point}, reference_photo=key))
            self.refresh(len(self.draft.landmarks) - 1)

    def remove_marker(self):
        index = self.selected.currentIndex()
        if index >= 0:
            self.draft.landmarks.pop(index)
            self.refresh(index)

    def place_marker(self, x, y):
        marker = self.selected_marker()
        if marker is None:
            self.status.setText("Place a marker on the reference first.")
            return
        point = source_position(self.draft, self.photo, (x * self.size[0], y * self.size[1]))
        if point is None:
            self.status.setText("Choose a point inside the photo.")
            return
        self.set_marker_position(marker, self.photo, point)
        self.status.setText("")
        self.refresh()

    def set_marker_position(self, marker, key, point, reference=False):
        marker.observations[key] = point
        if key in marker.hidden:
            marker.hidden.remove(key)
        origin = marker.reference_photo or self.draft.reference
        if reference and key == origin:
            marker.x, marker.y = displayed_position(self.draft, key, point)

    def nudge_marker(self, x, y, reference=False):
        marker = self.selected_marker()
        key = self.reference_key() if reference else self.photo
        if marker is None or key in marker.hidden:
            return
        point = marker.observations.get(key)
        if point is None and reference:
            location = marker_on_reference(self.draft, marker, key)
            if location is not None:
                point = source_position(self.draft, key, location)
        if point is None:
            return
        photo = self.draft.photos[key]
        width, height = basis_size(photo)
        step_x, step_y = width / photo.width, height / photo.height
        new_x = max(0.0, min(point[0] + step_x * x, width - step_x))
        new_y = max(0.0, min(point[1] + step_y * y, height - step_y))
        self.set_marker_position(marker, key, [new_x, new_y], reference)
        self.draw_marks()

    def toggle_hidden(self, hidden):
        marker = self.selected_marker()
        if marker is None:
            return
        if hidden and self.photo not in marker.hidden:
            marker.hidden.append(self.photo)
        elif not hidden and self.photo in marker.hidden:
            marker.hidden.remove(self.photo)
        self.refresh()

    def find_matches(self):
        found = Tracker(self.draft, self.reference_key(), include_origin=False).observe(self.photo)
        if found:
            self.status.setText(f"Found {found} new matching markers. Check their positions before applying.")
        else:
            self.status.setText("No new matches found. You can place matches by hand.")
        self.refresh()

    def align_current(self):
        reference = self.reference_key()
        if self.photo == reference:
            self.show_pair_status()
            return False
        result = fit_landmarks(self.draft, self.photo, reference)
        if result.adjustment is None:
            self.status.setText(result.reason)
            return False
        self.draft.adjustments[self.photo] = result.adjustment
        visible = sum(marker_on_reference(self.draft, marker, reference) is not None
                      for marker in visible_landmarks(self.draft, self.photo))
        if result.used == visible:
            self.review.discard(self.photo)
            self.update_review_labels()
        self.status.setText(f"Aligned using {result.used} of {visible} visible markers.")
        self.refresh()
        return True

    def track_sequence(self):
        reference = self.reference_key()
        photos = [key for key in self.photo_labels if key != reference]
        staged = deepcopy(self.draft)
        tracker = Tracker(staged, reference)
        progress = QProgressDialog("Finding markers in selected photos…", "Cancel", 0, len(photos), self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        applied = 0
        review = set()
        for index, key in enumerate(photos):
            progress.setValue(index)
            if progress.wasCanceled():
                return
            tracker.observe(key)
            result = fit_landmarks(staged, key)
            visible = len(visible_landmarks(staged, key))
            enough = result.used >= min(2, len(staged.landmarks))
            if result.adjustment is not None and enough and result.used == visible:
                staged.adjustments[key] = result.adjustment
                applied += 1
            else:
                review.add(key)
        progress.setValue(len(photos))
        self.draft = staged
        self.review = review
        self.update_review_labels()
        self.status.setText(f"Aligned {applied} photos. {len(review)} need marker review.")
        self.refresh()
