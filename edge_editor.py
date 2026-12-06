# SPDX-License-Identifier: GPL-3.0-only
"""Align a physical edge using matching points on two photos."""

from itertools import combinations

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QSlider, QStackedWidget, QVBoxLayout, QWidget

from alignment import photo_geometry
from landmarks import reference_crop, reference_size
from project import Warp, image_at
from video import aligned_image, output_size
from warping import MAX_PINS, LocalWarp, project_points
from widgets import FrameView, MarkerView, button, label, pixel_image


def fit_edge(project, key, reference_points, photo_points):
    """Convert shared-frame correspondences into bounded local warp pins."""
    if len(reference_points) != len(photo_points) or len(reference_points) < 2:
        raise ValueError("Mark at least two matching points on the edge.")
    warp = project.warps.get(key, Warp())
    geometry = photo_geometry(project, key, warp=warp)
    canvas = reference_size(project)
    clicked = project_points(photo_points, geometry.inverse_adjustment)
    targets = project_points(reference_points, geometry.inverse_adjustment)
    minimum_spacing = geometry.local.minimum_spacing
    for points in (clicked, targets):
        distances = np.linalg.norm(points[:, None] - points[None, :], axis=-1)
        distances[np.diag_indices_from(distances)] = np.inf
        if distances.min() < minimum_spacing:
            raise ValueError("Spread the matching points farther apart along the edge.")

    if np.linalg.norm(clicked - targets, axis=1).max() < .25:
        return warp

    # Sample the old warp first, so a new guide still identifies the pixel the user clicked.
    sources = clicked + np.column_stack(geometry.local.offsets(*clicked.T))
    guide_pins = np.column_stack((sources, targets)).tolist()
    retained = []
    nearby = []
    for pin in warp.pins:
        target_distance = np.linalg.norm(targets - pin[2:], axis=1).min()
        if target_distance < minimum_spacing:
            continue
        index = len(retained)
        retained.append(pin)
        old_distance = np.linalg.norm(clicked - pin[2:], axis=1).min()
        if old_distance < minimum_spacing:
            nearby.append((float(old_distance), index))

    # A previous pin on the same edge can pull against the new marks. Keep as many
    # existing pins as the bounded warp allows, and keep unrelated pins in every trial.
    indices = [index for _, index in sorted(nearby)]
    minimum_replacements = max(0, len(retained) + len(guide_pins) - MAX_PINS)
    if minimum_replacements > len(indices):
        raise ValueError("There are too many local pins. Use fewer point pairs or remove a pin in Local pins.")
    last_error = None
    for count in range(minimum_replacements, len(indices) + 1):
        for removed in combinations(indices, count):
            pins = [pin for index, pin in enumerate(retained) if index not in removed] + guide_pins
            try:
                LocalWarp(pins, canvas)
            except (ValueError, np.linalg.LinAlgError) as error:
                last_error = error
                continue
            return Warp(warp.corners, pins)
    raise last_error


class EdgeEditor(QDialog):
    def __init__(self, parent, project, key, reference, photo_name, reference_name):
        super().__init__(parent)
        self.setWindowTitle("Align an edge")
        self.resize(1050, 650)
        self.project = project
        self.key = key
        self.warp = project.warps.get(key, Warp())
        self.canvas = reference_size(project)
        self.crop = reference_crop(project)
        self.size = output_size(self.crop, 1040, 500)
        self.points = [[], []]
        self.selected = [-1, -1]
        self.views = []
        self.original_frames = []

        layout = QVBoxLayout(self)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)

        marks_page = QWidget()
        marking = QVBoxLayout(marks_page)
        instructions = label(
            "Click a point on the reference edge, then the same spot on the photo you’re editing. "
            "Use two or more points along the edge. A joint or screw is a good guide.", "muted")
        instructions.setWordWrap(True)
        marking.addWidget(instructions)
        images = QHBoxLayout()
        for side, (photo, name) in enumerate(((reference, reference_name), (key, photo_name))):
            column = QVBoxLayout()
            title = f"{'Reference' if side == 0 else 'Editing'} · {name}"
            column.addWidget(label(title))
            view = MarkerView()
            view.setAccessibleName(title)
            view.set_mapping(project, photo, self.canvas)
            view.set_original(image_at(project.photos[photo]))
            frame = aligned_image(project, photo, self.crop, self.size, image=view.original)
            self.original_frames.append(frame)
            view.show_image(pixel_image(frame))
            view.picked.connect(lambda x, y, side=side: self.place_point(side, x, y))
            view.marker_selected.connect(lambda index, side=side: self.select_point(side, index))
            view.nudged.connect(lambda dx, dy, side=side: self.nudge_point(side, dx, dy))
            self.views.append(view)
            column.addWidget(view, 1)
            images.addLayout(column, 1)
        marking.addLayout(images, 1)
        self.magnify = QCheckBox("Magnifier")
        self.magnify.setChecked(True)
        for view in self.views:
            self.magnify.toggled.connect(view.show_magnifier)
        marking.addWidget(self.magnify)
        self.pages.addWidget(marks_page)

        self.adjusted = self.original_frames[1]
        preview_page = QWidget()
        preview_layout = QVBoxLayout(preview_page)
        self.overlay = FrameView()
        self.overlay.setAccessibleName("Edge alignment preview")
        preview_layout.addWidget(self.overlay, 1)
        blend = QHBoxLayout()
        blend.addWidget(label(reference_name, "muted"))
        self.mix = QSlider(Qt.Orientation.Horizontal)
        self.mix.setRange(0, 100)
        self.mix.setValue(50)
        self.mix.setAccessibleName("Blend reference and edited photo")
        self.mix.valueChanged.connect(self.draw_preview)
        blend.addWidget(self.mix, 1)
        blend.addWidget(label(photo_name, "muted"))
        preview_layout.addLayout(blend)
        self.before = QCheckBox("Show before")
        self.before.toggled.connect(self.draw_preview)
        preview_layout.addWidget(self.before)
        self.pages.addWidget(preview_page)

        self.message = label("", "muted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        self.undo = button("Undo last mark")
        self.undo.clicked.connect(self.undo_mark)
        actions.addWidget(self.undo)
        self.back = button("Back to marks")
        self.back.clicked.connect(self.return_to_marks)
        actions.addWidget(self.back)
        actions.addStretch()
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.preview = button("Preview alignment", primary=True)
        self.preview.clicked.connect(self.preview_alignment)
        actions.addWidget(self.preview)
        self.apply = button("Use alignment", primary=True)
        self.apply.clicked.connect(self.accept)
        actions.addWidget(self.apply)
        layout.addLayout(actions)
        self.return_to_marks()

    def place_point(self, side, x, y):
        point = np.array([x, y]) * self.canvas
        view = self.views[side]
        raw = view.mapping.inverse([point])[0]
        if not np.all((raw >= 0) & (raw < view.source_size)):
            self.message.setText("Click on a part of the photo that’s visible.")
            return
        pending = len(self.points[0]) > len(self.points[1])
        if side == 1 and not pending:
            self.message.setText("Mark the next point on the reference first.")
            return
        if side == 0 and not pending and len(self.points[0]) == MAX_PINS:
            self.message.setText(f"Use up to {MAX_PINS} matching point pairs.")
            return
        if side == 0 and pending:
            self.points[0][-1] = point
        else:
            self.points[side].append(point)
        self.select_point(side, len(self.points[side]) - 1)

    def select_point(self, side, index):
        self.selected[side] = index
        self.update_marks()

    def nudge_point(self, side, dx, dy):
        index = self.selected[side]
        if index < 0:
            return
        view = self.views[side]
        height, width = view.original.shape[:2]
        raw = view.mapping.inverse([self.points[side][index]])[0]
        step = np.asarray(view.source_size) / (width, height)
        moved = raw + step * (dx, dy)
        if np.all((moved >= 0) & (moved < view.source_size)):
            self.points[side][index] = view.mapping.forward([moved])[0]
            self.update_marks()

    def undo_mark(self):
        if len(self.points[0]) == len(self.points[1]):
            self.points[1].pop()
        else:
            self.points[0].pop()
        self.selected = [min(index, len(points) - 1) for index, points in zip(self.selected, self.points)]
        self.update_marks()

    def update_marks(self):
        for side, (view, points) in enumerate(zip(self.views, self.points)):
            view.marks = [(i + 1, x, y, i == self.selected[side])
                          for i, (x, y) in enumerate(np.asarray(points).reshape(-1, 2) / self.canvas)]
            view.update()
        count = len(self.points[1])
        pending = len(self.points[0]) > count
        if pending:
            self.message.setText(f"Mark point {count + 1} on the photo you’re editing.")
        elif count == MAX_PINS:
            self.message.setText(f"{count} matching pairs. Preview the alignment to check the edge.")
        else:
            self.message.setText(f"Mark point {count + 1} on the reference, or preview the alignment."
                                 if count >= 2 else f"Mark point {count + 1} on the reference.")
        self.preview.setEnabled(count >= 2 and not pending)
        self.undo.setEnabled(bool(self.points[0]))

    def preview_alignment(self):
        try:
            candidate = fit_edge(self.project, self.key, *self.points)
        except (ValueError, np.linalg.LinAlgError) as error:
            self.message.setText(str(error))
            return
        self.warp = candidate
        self.adjusted = aligned_image(self.project, self.key, self.crop, self.size,
                                      image=self.views[1].original, warp=self.warp)
        previous = self.project.warps.get(self.key, Warp())
        unchanged = self.warp == previous
        self.pages.setCurrentIndex(1)
        self.preview.hide()
        self.undo.hide()
        self.back.show()
        self.apply.show()
        self.apply.setEnabled(not unchanged)
        self.before.setChecked(False)
        message = "These points already line up." if unchanged else "Use the slider and Show before to check the edge."
        if any(pin not in self.warp.pins for pin in previous.pins):
            message += " This preview updates existing local pins near the marks."
        self.message.setText(message)
        self.draw_preview()

    def draw_preview(self):
        edited = self.original_frames[1] if self.before.isChecked() else self.adjusted
        mix = self.mix.value() / 100
        self.overlay.show_image(pixel_image(cv2.addWeighted(self.original_frames[0], 1 - mix, edited, mix, 0)))

    def return_to_marks(self):
        self.pages.setCurrentIndex(0)
        self.back.hide()
        self.apply.hide()
        self.preview.show()
        self.undo.show()
        self.update_marks()
