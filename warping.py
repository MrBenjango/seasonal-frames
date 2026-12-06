# SPDX-License-Identifier: GPL-3.0-only
"""Perspective correction and bounded local displacement in the shared frame."""

import cv2
import numpy as np


MAX_PINS = 12


def frame_corners(size):
    width, height = size
    return np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float64)


def project_points(points, matrix):
    points = np.asarray(points, dtype=np.float64)
    homogeneous = np.column_stack((points, np.ones(len(points)))) @ matrix.T
    return homogeneous[:, :2] / homogeneous[:, 2, None]


def perspective_matrix(offsets, size):
    if not offsets:
        return np.eye(3)
    corners = frame_corners(size)
    delta = np.asarray(offsets, dtype=np.float64)
    moved = (corners + delta).astype(np.float32)
    if np.linalg.norm(delta, axis=1).max() > min(size) * .16 or not cv2.isContourConvex(moved):
        raise ValueError("Keep the corners close to the original frame.")
    return cv2.getPerspectiveTransform(corners.astype(np.float32), moved)


def influence(distance):
    return np.maximum(1 - distance, 0) ** 4 * (1 + 4 * distance)


class LocalWarp:
    def __init__(self, pins, size):
        self.radius = min(size) * .32
        self.minimum_spacing = self.radius * .12
        self.targets = np.empty((0, 2))
        self.weights = np.empty((0, 2))
        if not pins:
            return
        pairs = np.asarray(pins, dtype=np.float64)
        source, self.targets = pairs[:, :2], pairs[:, 2:]
        distances = np.linalg.norm(self.targets[:, None] - self.targets[None, :], axis=-1)
        closest = distances + np.eye(len(pairs)) * self.radius
        if closest.min() < self.minimum_spacing:
            raise ValueError("Spread the local pins farther apart.")
        self.weights = np.linalg.solve(influence(distances / self.radius), source - self.targets)
        # A bounded gradient keeps the map invertible and limits bending around pins.
        if np.linalg.norm(self.weights, axis=1).sum() * 2.11 > .65 * self.radius:
            raise ValueError("Use smaller local moves to keep the image from bending too much.")

    def offsets(self, x, y):
        x_offset = np.zeros_like(x)
        y_offset = np.zeros_like(y)
        for (px, py), (dx, dy) in zip(self.targets, self.weights):
            weight = influence(np.hypot(x - px, y - py) / self.radius)
            x_offset += dx * weight
            y_offset += dy * weight
        return x_offset, y_offset

    def forward(self, points):
        if not len(self.targets) or not len(points):
            return points
        moved = points.copy()
        for _ in range(36):
            updated = points - np.column_stack(self.offsets(*moved.T))
            if np.max(np.abs(updated - moved)) < .001:
                return updated
            moved = updated
        return moved


class PhotoTransform:
    def __init__(self, automatic, adjustment, size, warp):
        self.corners = bool(warp.corners)
        self.local = LocalWarp(warp.pins, size)
        self.before_local = perspective_matrix(warp.corners, size) @ automatic
        self.adjustment = adjustment
        self.inverse_adjustment = np.linalg.inv(adjustment)
        self.inverse_before_local = np.linalg.inv(self.before_local)

    def forward(self, points):
        warped = self.local.forward(project_points(points, self.before_local))
        return project_points(warped, self.adjustment)

    def inverse(self, points):
        locations = project_points(points, self.inverse_adjustment)
        locations += np.column_stack(self.local.offsets(*locations.T))
        return project_points(locations, self.inverse_before_local)

    def render(self, image, source_size, crop, size, interpolation=cv2.INTER_LINEAR):
        x, y, width, height = crop
        output_w, output_h = size
        source_w, source_h = source_size
        image_h, image_w = image.shape[:2]
        source_to_basis = np.diag([source_w / image_w, source_h / image_h, 1.0])
        fx, fy = output_w / width, output_h / height
        viewport = np.array([[fx, 0, -fx * x], [0, fy, -fy * y], [0, 0, 1]])
        if not len(self.local.targets):
            matrix = viewport @ self.adjustment @ self.before_local @ source_to_basis
            if self.corners:
                return cv2.warpPerspective(image, matrix, size, flags=interpolation)
            return cv2.warpAffine(image, matrix[:2], size, flags=interpolation)

        # Map the output straight to the original pixels, so both edits use one resample.
        grid_y, grid_x = np.ogrid[:output_h, :output_w]
        inv = (self.inverse_adjustment @ np.linalg.inv(viewport)).astype(np.float32)
        local_x = (inv[0, 0] * grid_x + inv[0, 1] * grid_y + inv[0, 2]).astype(np.float32)
        local_y = (inv[1, 0] * grid_x + inv[1, 1] * grid_y + inv[1, 2]).astype(np.float32)
        dx, dy = self.local.offsets(local_x, local_y)
        local_x += dx
        local_y += dy
        inv = (np.linalg.inv(source_to_basis) @ self.inverse_before_local).astype(np.float32)
        denominator = inv[2, 0] * local_x + inv[2, 1] * local_y + inv[2, 2]
        map_x = (inv[0, 0] * local_x + inv[0, 1] * local_y + inv[0, 2]) / denominator
        map_y = (inv[1, 0] * local_x + inv[1, 1] * local_y + inv[1, 2]) / denominator
        return cv2.remap(image, map_x, map_y, interpolation)
