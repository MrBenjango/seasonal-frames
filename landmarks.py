# SPDX-License-Identifier: GPL-3.0-only
"""Track user-selected details in the shared photo frame."""

from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np

from alignment import adjustment_matrix, basis_size, homogeneous, photo_geometry, transform
from project import Adjustment, Landmark, Project
from video import aligned_image


def reference_size(project: Project) -> tuple[int, int]:
    return basis_size(project.photos[project.reference])


def reference_crop(project: Project) -> tuple[float, float, float, float]:
    return 0.0, 0.0, *reference_size(project)


def source_position(project: Project, key: str, point) -> list[float] | None:
    x, y = photo_geometry(project, key).inverse([point])[0]
    width, height = basis_size(project.photos[key])
    if 0 <= x < width and 0 <= y < height:
        return [float(x), float(y)]
    return None


def displayed_position(project: Project, key: str, point) -> tuple[float, float]:
    x, y = photo_geometry(project, key).forward([point])[0]
    return float(x), float(y)


def marker_on_reference(project: Project, marker: Landmark, key: str) -> tuple[float, float] | None:
    if key in marker.hidden:
        return None
    if key in marker.observations:
        return displayed_position(project, key, marker.observations[key])
    if key == project.reference and marker.reference_photo in ("", key):
        inverse = cv2.invertAffineTransform(np.asarray(project.alignments[key].matrix, dtype=np.float64))
        original = transform(np.asarray([[marker.x, marker.y]]), inverse)[0]
        return displayed_position(project, key, original)
    return None


def visible_landmarks(project: Project, key: str) -> list[Landmark]:
    return [marker for marker in project.landmarks if key not in marker.hidden]


@dataclass
class Fit:
    used: int
    adjustment: Adjustment | None = None
    reason: str = ""


def fit_landmarks(project: Project, key: str, reference: str | None = None) -> Fit:
    visible = visible_landmarks(project, key)
    pairs = []
    for marker in visible:
        if key not in marker.observations:
            continue
        target = marker_on_reference(project, marker, reference) if reference else (marker.x, marker.y)
        if target is not None:
            pairs.append((marker.observations[key], target))
    if not pairs:
        reason = "Place a matching marker on both photos." if visible else "All markers are marked as not visible."
        return Fit(0, reason=reason)
    raw, target = (np.asarray(array, dtype=np.float64) for array in zip(*pairs))
    source = photo_geometry(project, key).forward(raw)
    centre = source.mean(axis=0)
    target_centre = target.mean(axis=0)
    linear = np.eye(2)
    if len(pairs) > 1:
        sx, sy = (source - centre).T
        tx, ty = (target - target_centre).T
        length = float(sx @ sx + sy @ sy)
        if length < 24:
            return Fit(len(pairs), reason="Spread the markers farther apart.")
        a = (sx @ tx + sy @ ty) / length
        b = (sx @ ty - sy @ tx) / length
        linear = np.asarray([[a, -b], [b, a]])
        scale = math.hypot(a, b)
        angle = abs(math.degrees(math.atan2(b, a)))
        if not 0.65 <= scale <= 1.55 or angle > 25:
            return Fit(len(pairs), reason="The matches imply a large change. Check the marker positions.")
    offset = target_centre - linear @ centre
    transform_fit = np.column_stack((linear, offset))
    errors = np.linalg.norm(transform(source, transform_fit) - target, axis=1)
    if float(errors.max()) > 4.0:
        return Fit(len(pairs), reason="The markers disagree. Check their positions on this photo.")

    return Fit(len(pairs), corrected_adjustment(project, key, transform_fit))


def corrected_adjustment(project: Project, key: str, correction: np.ndarray) -> Adjustment:
    size = reference_size(project)
    previous = project.adjustments.get(key, Adjustment())
    combined = homogeneous(correction) @ adjustment_matrix(previous, size)
    rotation = math.degrees(math.atan2(combined[0, 1], combined[0, 0]))
    scale = math.hypot(combined[0, 0], combined[0, 1])
    x, y = transform(np.asarray([np.asarray(size) / 2]), combined[:2])[0] - np.asarray(size) / 2
    return Adjustment(float(x), float(y), rotation, scale)


def detail_image(frame: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0.8)
    x_gradient = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    y_gradient = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.merge((x_gradient, y_gradient))


def marker_match(reference: np.ndarray, image: np.ndarray, x: float, y: float) -> list[float] | None:
    height, width = reference.shape[:2]
    radius = min(15, max(7, min(width, height) // 40))
    cx, cy = round(x), round(y)
    if not (radius <= cx < width - radius and radius <= cy < height - radius):
        return None
    template = reference[cy - radius:cy + radius + 1, cx - radius:cx + radius + 1]
    if template.std() < 9:
        return None
    roam = max(12, min(65, round(min(width, height) * 0.11)))
    x0, x1 = max(0, cx - roam - radius), min(width, cx + roam + radius + 1)
    y0, y1 = max(0, cy - roam - radius), min(height, cy + roam + radius + 1)
    correlations = cv2.matchTemplate(image[y0:y1, x0:x1], template, cv2.TM_CCOEFF_NORMED)
    _, best, _, peak = cv2.minMaxLoc(correlations)
    if best < 0.63:
        return None
    px, py = peak
    correlations[max(0, py - 5):py + 6, max(0, px - 5):px + 6] = -1
    if best - float(correlations.max()) < 0.065:
        return None
    return [float(x0 + px + radius + x - cx), float(y0 + py + radius + y - cy)]


class Tracker:
    def __init__(self, project: Project, reference: str | None = None, *, include_origin=True):
        self.project = project
        self.size = reference_size(project)
        self.crop = reference_crop(project)
        reference = reference or project.reference
        details = {}
        self.templates = []
        for marker in project.landmarks:
            samples = []
            origin = marker.reference_photo or project.reference
            sources = dict.fromkeys((reference, origin)) if include_origin else (reference,)
            for key in sources:
                location = marker_on_reference(project, marker, key)
                if location is None:
                    continue
                if key not in details:
                    pixels = aligned_image(project, key, self.crop, self.size)
                    details[key] = detail_image(pixels)
                samples.append((details[key], location))
            self.templates.append((marker, samples))

    def observe(self, key: str) -> int:
        pending = [(marker, samples) for marker, samples in self.templates
                   if samples and key not in marker.observations and key not in marker.hidden]
        if not pending:
            return 0
        image = aligned_image(self.project, key, self.crop, self.size)
        detail = detail_image(image)
        found = 0
        for marker, samples in pending:
            for sample, (x, y) in samples:
                match = marker_match(sample, detail, x, y)
                if match is None:
                    continue
                point = source_position(self.project, key, match)
                if point is not None:
                    marker.observations[key] = point
                    found += 1
                    break
        return found
