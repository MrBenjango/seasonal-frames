# SPDX-License-Identifier: GPL-3.0-only
"""Interactive perspective and local adjustments for one photo."""

from copy import deepcopy

import cv2
import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QSlider, QVBoxLayout,
)

from alignment import adjustment_matrix, photo_geometry
from landmarks import reference_size
from project import Adjustment, Warp, image_at
from video import aligned_image, output_size
from warping import MAX_PINS, frame_corners, perspective_matrix, project_points
from widgets import FrameView, button, label, pixel_image


class WarpView(FrameView):
    picked = Signal(float, float)
    dragged = Signal(float, float)
    nudged = Signal(float, float)

    def __init__(self, crop):
        super().__init__()
        self.crop = crop
        self.handles = []
        self.selection = -1
        self.corners = True
        self.dragging = False
        self.setAccessibleName("Alignment overlay with adjustable corners and local pins")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def frame_point(self, point):
        x, y, width, height = self.crop
        return (x + width * (point.x() - self.surface.x()) / self.surface.width(),
                y + height * (point.y() - self.surface.y()) / self.surface.height())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.surface.contains(event.position()):
            self.setFocus()
            self.dragging = True
            self.picked.emit(*self.frame_point(event.position()))

    def mouseMoveEvent(self, event):
        if self.dragging and not self.surface.isEmpty():
            self.dragged.emit(*self.frame_point(event.position()))

    def mouseReleaseEvent(self, event):
        self.dragging = False

    def keyPressEvent(self, event):
        directions = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                      Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if event.key() in directions:
            self.nudged.emit(*directions[event.key()])
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.surface.isEmpty():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, top, width, height = self.crop
        points = [QPointF(self.surface.x() + (x - left) * self.surface.width() / width,
                          self.surface.y() + (y - top) * self.surface.height() / height)
                  for x, y in self.handles]
        if self.corners and len(points) == 4:
            painter.setPen(QPen(QColor("#a7c8eb"), 1, Qt.PenStyle.DashLine))
            for first, second in zip(points, points[1:] + points[:1]):
                painter.drawLine(first, second)
        for index, point in enumerate(points):
            painter.setPen(QPen(QColor("#f8c583" if index == self.selection else "#b6d1f5"), 2))
            painter.setBrush(QColor("#13171c"))
            painter.drawEllipse(point, 7, 7)
            painter.drawText(point + QPointF(10, -7), str(index + 1))


class WarpEditor(QDialog):
    def __init__(self, parent, project, key, compare, photo_name, compare_name):
        super().__init__(parent)
        self.setWindowTitle("Perspective and local warp")
        self.resize(1050, 705)
        self.project = project
        self.key = key
        self.selection = -1
        self.warp = deepcopy(project.warps.get(key, Warp()))
        self.previous = deepcopy(self.warp)
        self.canvas = reference_size(project)
        self.corners = frame_corners(self.canvas)
        width, height = self.canvas
        margin = min(width, height) * .13
        self.crop = (-margin, -margin, width + 2 * margin, height + 2 * margin)
        self.size = output_size(self.crop, 940, 520)
        self.adjust = adjustment_matrix(project.adjustments.get(key, Adjustment()), self.canvas)
        self.undo_adjust = np.linalg.inv(self.adjust)
        self.source = image_at(project.photos[key], max(self.size) * 2)
        self.comparison = aligned_image(project, compare, self.crop, self.size)
        self.initial = aligned_image(project, key, self.crop, self.size, image=self.source, warp=self.previous)
        self.refresh = QTimer(self)
        self.refresh.setInterval(24)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.draw)

        root = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(["Perspective corners", "Local pins"])
        self.mode.currentIndexChanged.connect(self.change_mode)
        controls.addWidget(self.mode)
        self.instructions = label("", "muted")
        self.instructions.setWordWrap(True)
        controls.addWidget(self.instructions, 1)
        root.addLayout(controls)

        self.view = WarpView(self.crop)
        self.view.picked.connect(self.pick)
        self.view.dragged.connect(self.move)
        self.view.nudged.connect(self.nudge)
        root.addWidget(self.view, 1)
        blend = QHBoxLayout()
        blend.addWidget(label(compare_name, "muted"))
        self.mix = QSlider(Qt.Orientation.Horizontal)
        self.mix.setRange(0, 100)
        self.mix.setValue(50)
        self.mix.setAccessibleName("Blend the reference and edited photo")
        self.mix.valueChanged.connect(self.queue_draw)
        blend.addWidget(self.mix, 1)
        blend.addWidget(label(photo_name, "muted"))
        root.addLayout(blend)

        actions = QHBoxLayout()
        self.before = QCheckBox("Show before")
        self.before.toggled.connect(self.queue_draw)
        actions.addWidget(self.before)
        self.remove = button("Remove selected pin")
        self.remove.clicked.connect(self.remove_pin)
        actions.addWidget(self.remove)
        self.reset = button("Reset corners")
        self.reset.clicked.connect(self.reset_mode)
        actions.addWidget(self.reset)
        self.status = label("", "attention")
        self.status.setWordWrap(True)
        actions.addWidget(self.status, 1)
        root.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.button(QDialogButtonBox.StandardButton.Apply)
        apply.setText("Use warp")
        apply.setProperty("primary", True)
        apply.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.change_mode()

    def change_mode(self):
        self.selection = -1
        self.status.clear()
        if self.mode.currentIndex() == 0:
            self.instructions.setText("Drag a corner to correct perspective. Use the arrow keys for small moves.")
            self.reset.setText("Reset corners")
        else:
            self.instructions.setText("Click to place a pin. Drag the part that needs to move. Add a pin without moving it to hold a nearby landmark in place.")
            self.reset.setText("Reset pins")
        self.draw()

    def locations(self):
        if self.mode.currentIndex() == 0:
            return self.corners + np.asarray(self.warp.corners or np.zeros((4, 2)))
        return np.asarray([pin[2:] for pin in self.warp.pins], dtype=np.float64).reshape(-1, 2)

    def pick(self, x, y):
        if self.before.isChecked():
            return
        point = project_points([[x, y]], self.undo_adjust)[0]
        positions = self.locations()
        distances = np.linalg.norm(positions - point, axis=1)
        self.selection = int(np.argmin(distances)) if len(positions) and distances.min() < 16 else -1
        if self.selection < 0 and self.mode.currentIndex() == 1:
            if not np.all((point >= 0) & (point <= self.canvas)):
                return
            if len(self.warp.pins) >= MAX_PINS:
                self.status.setText(f"Use up to {MAX_PINS} local pins per photo.")
                return
            local = photo_geometry(self.project, self.key, warp=self.warp).local
            source = point + np.asarray(local.offsets(*point))
            changed = Warp(self.warp.corners, [*self.warp.pins, [*map(float, source), *map(float, point)]])
            if self.use(changed):
                self.selection = len(self.warp.pins) - 1
        self.queue_draw()

    def move(self, x, y):
        if self.selection < 0 or self.before.isChecked():
            return
        point = project_points([[x, y]], self.undo_adjust)[0]
        if self.mode.currentIndex() == 0:
            corners = self.locations()
            corners[self.selection] = point
            self.change_corners((corners - self.corners).tolist())
        else:
            pins = deepcopy(self.warp.pins)
            pins[self.selection][2:] = point.tolist()
            self.use(Warp(self.warp.corners, pins))

    def change_corners(self, corners):
        try:
            old = perspective_matrix(self.warp.corners, self.canvas)
            new = perspective_matrix(corners, self.canvas)
            pins = deepcopy(self.warp.pins)
            if pins:
                positions = project_points([pin[:2] for pin in pins], new @ np.linalg.inv(old))
                for pin, point in zip(pins, positions):
                    pin[:2] = point.tolist()
            self.use(Warp(corners, pins))
        except ValueError as error:
            self.status.setText(str(error))

    def nudge(self, dx, dy):
        if self.selection >= 0:
            world = project_points([self.locations()[self.selection] + (dx, dy)], self.adjust)[0]
            self.move(*world)

    def remove_pin(self):
        if self.mode.currentIndex() == 1 and self.selection >= 0:
            pins = [pin for index, pin in enumerate(self.warp.pins) if index != self.selection]
            if self.use(Warp(self.warp.corners, pins)):
                self.selection = -1

    def reset_mode(self):
        if self.mode.currentIndex() == 0:
            self.change_corners([])
        else:
            self.use(Warp(self.warp.corners))
        self.selection = -1
        self.queue_draw()

    def use(self, candidate):
        try:
            photo_geometry(self.project, self.key, warp=candidate)
        except (ValueError, np.linalg.LinAlgError) as error:
            self.status.setText(str(error))
            return False
        self.warp = candidate
        self.status.clear()
        self.queue_draw()
        return True

    def queue_draw(self):
        if not self.refresh.isActive():
            self.refresh.start()

    def draw(self):
        before = self.before.isChecked()
        pixels = self.initial if before else aligned_image(self.project, self.key, self.crop, self.size,
                                                           image=self.source, warp=self.warp)
        blend = self.mix.value() / 100
        self.view.corners = self.mode.currentIndex() == 0
        self.view.selection = self.selection
        self.view.handles = [] if before else project_points(self.locations(), self.adjust)
        self.remove.setVisible(not self.view.corners)
        self.remove.setEnabled(self.selection >= 0 and not before)
        self.reset.setEnabled(not before)
        self.view.show_image(pixel_image(cv2.addWeighted(self.comparison, 1 - blend, pixels, blend, 0)))
