# SPDX-License-Identifier: GPL-3.0-only
"""Feature-based registration and chronological shot selection."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import combinations
import math

import cv2
import numpy as np

from project import Adjustment, Alignment, Photo, Project, Scene, Warp, group_photos, image_at
from warping import PhotoTransform

EDGE = 900
ALIGNMENT_VERSION = 2
cv2.setNumThreads(2)


def basis_size(photo: Photo) -> tuple[int, int]:
    ratio = min(1.0, EDGE / max(photo.width, photo.height))
    return max(1, round(photo.width * ratio)), max(1, round(photo.height * ratio))


def homogeneous(matrix) -> np.ndarray:
    return np.vstack((np.asarray(matrix, dtype=np.float64), [0, 0, 1]))


def centre_fit(source: tuple[int, int], target: tuple[int, int]) -> np.ndarray:
    scale = max(target[0] / source[0], target[1] / source[1])
    return np.array([[scale, 0, (target[0] - scale * source[0]) / 2],
                     [0, scale, (target[1] - scale * source[1]) / 2]])


def adjustment_matrix(adjustment: Adjustment, size: tuple[int, int]) -> np.ndarray:
    width, height = size
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), adjustment.rotation, adjustment.scale)
    matrix[:, 2] += (adjustment.x, adjustment.y)
    return homogeneous(matrix)


def photo_matrix(project: Project, key: str, adjustment: Adjustment | None = None) -> np.ndarray:
    size = basis_size(project.photos[project.reference])
    adjustment = adjustment if adjustment is not None else project.adjustments.get(key, Adjustment())
    return (adjustment_matrix(adjustment, size) @ homogeneous(project.alignments[key].matrix))[:2]


def photo_geometry(project: Project, key: str, adjustment=None, warp=None) -> PhotoTransform:
    size = basis_size(project.photos[project.reference])
    adjustment = adjustment if adjustment is not None else project.adjustments.get(key, Adjustment())
    warped = warp if warp is not None else project.warps.get(key, Warp())
    return PhotoTransform(homogeneous(project.alignments[key].matrix), adjustment_matrix(adjustment, size), size, warped)


@dataclass
class Features:
    gray: np.ndarray
    points: np.ndarray
    descriptors: np.ndarray | None
    signature: np.ndarray
    sharpness: float


@dataclass
class Match:
    matrix: np.ndarray
    source: np.ndarray
    target: np.ndarray
    score: float


def detect_details(gray: np.ndarray, detector):
    normalized = cv2.createCLAHE(clipLimit=2.0).apply(gray)
    keypoints, descriptors = detector.detectAndCompute(normalized, None)
    points = np.asarray([point.pt for point in keypoints], dtype=np.float32).reshape(-1, 2)
    return normalized, points, descriptors


def features(photo: Photo, detector) -> Features:
    from PIL import Image

    image = image_at(photo, EDGE).resize(basis_size(photo), Image.Resampling.BILINEAR)
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    normalized, points, descriptors = detect_details(gray, detector)

    small = cv2.resize(normalized, (36, 28), interpolation=cv2.INTER_AREA).astype(np.float32)
    smooth = cv2.GaussianBlur(small, (5, 5), 1.0)
    detail = (small - smooth).ravel()
    detail /= max(np.linalg.norm(detail), 1.0)
    return Features(gray, points, descriptors, detail, float(cv2.Laplacian(gray, cv2.CV_32F).var()))


def transform(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    return points @ matrix[:, :2].T + matrix[:, 2]


def fit(source: Features, target: Features, matcher) -> Match | None:
    if source.descriptors is None or target.descriptors is None or len(target.points) < 2:
        return None
    pairs = matcher.knnMatch(source.descriptors, target.descriptors, k=2)
    # A target point gets at most one vote. This helps reject repeated patterns.
    unique = {}
    for pair in pairs:
        if len(pair) == 2 and pair[0].distance < 0.76 * pair[1].distance:
            first = pair[0]
            existing = unique.get(first.trainIdx)
            if existing is None or first.distance < existing.distance:
                unique[first.trainIdx] = first
    if len(unique) < 8:
        return None

    first = np.asarray([source.points[item.queryIdx] for item in unique.values()])
    second = np.asarray([target.points[item.trainIdx] for item in unique.values()])
    matrix, mask = cv2.estimateAffinePartial2D(
        first, second, method=cv2.RANSAC, ransacReprojThreshold=3.3,
        maxIters=1800, confidence=0.995, refineIters=15,
    )
    if matrix is None or mask is None:
        return None
    accepted = mask.ravel().astype(bool)
    count = int(accepted.sum())
    if count < 8 or count / len(unique) < 0.24:
        return None
    first, second = first[accepted], second[accepted]
    frame_area = target.gray.shape[0] * target.gray.shape[1]
    spread = cv2.contourArea(cv2.convexHull(second)) / frame_area
    scale = math.hypot(matrix[0, 0], matrix[1, 0])
    angle = abs(math.degrees(math.atan2(matrix[1, 0], matrix[0, 0])))
    if spread < 0.012 or not 0.50 < scale < 2.0 or angle > 30:
        return None
    error = float(np.median(np.linalg.norm(transform(first, matrix) - second, axis=1)))
    score = error / 4 + 5 / math.sqrt(count) + max(0.12 - spread, 0) * 4
    return Match(matrix, first, second, score)


def translation_fallback(source: Features, target: Features) -> np.ndarray | None:
    if source.gray.shape != target.gray.shape or min(source.gray.shape) < 8:
        return None
    height, width = source.gray.shape
    source_edges = cv2.Laplacian(cv2.GaussianBlur(source.gray, (3, 3), 0), cv2.CV_32F)
    target_edges = cv2.Laplacian(cv2.GaussianBlur(target.gray, (3, 3), 0), cv2.CV_32F)
    window = cv2.createHanningWindow((width, height), cv2.CV_32F)
    (x, y), response = cv2.phaseCorrelate(source_edges, target_edges, window)
    if response < 0.40 or abs(x) > width * 0.13 or abs(y) > height * 0.13:
        return None
    return np.array([[1.0, 0.0, x], [0.0, 1.0, y]])


def choose_reference(groups, indexed):
    keys = list(indexed)
    signatures = np.stack([indexed[key].signature for key in keys])
    positions = {key: index for index, key in enumerate(keys)}
    buckets = [[positions[photo.key] for photo in items] for items in groups.values()]
    scores = np.empty(len(keys), dtype=np.float32)
    for start in range(0, len(keys), 128):
        similarities = signatures[start:start + 128] @ signatures.T
        scores[start:start + len(similarities)] = np.mean(
            [np.max(similarities[:, bucket], axis=1) for bucket in buckets], axis=0
        )
    ranking = {
        key: float(score) + min(math.log1p(indexed[key].sharpness), 8) * 0.009
        for key, score in zip(keys, scores)
    }
    return max(ranking, key=ranking.get), ranking


def register(project: Project, groups, indexed, matcher, progress, cancel):
    preferred, ranking = choose_reference(groups, indexed)
    if project.reference not in indexed:
        project.reference = preferred
        project.alignments.clear()
    reference = project.reference
    target_size = basis_size(project.photos[reference])
    project.alignments[reference] = Alignment(np.eye(2, 3).tolist(), 0.20, True)

    # Keep anchors spread through time so seasonal differences have nearby matches.
    group_list = list(groups.values())
    anchor_keys = [reference]
    for index in np.unique(np.linspace(0, len(group_list) - 1, min(7, len(group_list))).round().astype(int)):
        candidates = sorted(group_list[index], key=lambda photo: ranking[photo.key], reverse=True)[:3]
        for photo in candidates:
            key = photo.key
            if key in anchor_keys:
                break
            known = project.alignments.get(key)
            if known is not None:
                if known.reliable:
                    anchor_keys.append(key)
                    break
                continue
            match = fit(indexed[key], indexed[reference], matcher)
            if match is not None:
                project.alignments[key] = Alignment(match.matrix.tolist(), match.score, True)
                anchor_keys.append(key)
                break

    pending = [key for key in indexed if key not in project.alignments]
    for number, key in enumerate(pending, 1):
        cancel()
        progress(number, len(pending), "Aligning photos")
        date = project.photos[key].date
        nearby = sorted(anchor_keys[1:], key=lambda anchor: abs(project.photos[anchor].date - date))
        choices = []
        for anchor in [reference, *nearby[:3]]:
            match = fit(indexed[key], indexed[anchor], matcher)
            if match is None:
                continue
            anchor_fit = project.alignments[anchor]
            matrix = (homogeneous(anchor_fit.matrix) @ homogeneous(match.matrix))[:2]
            score = match.score + (0 if anchor == reference else 0.30 + 0.14 * anchor_fit.score)
            choices.append((score, matrix))
        if choices:
            score, matrix = min(choices, key=lambda item: item[0])
            project.alignments[key] = Alignment(matrix.tolist(), score, True)
        else:
            translation = translation_fallback(indexed[key], indexed[reference])
            matrix = translation if translation is not None else centre_fit(basis_size(project.photos[key]), target_size)
            project.alignments[key] = Alignment(matrix.tolist(), 2.0 if translation is not None else 5.5, False)

    # Bridge difficult dates through a nearby successfully placed candidate.
    aligned = [key for key, item in project.alignments.items() if item.reliable and key in indexed]
    for key in pending:
        cancel()
        if project.alignments[key].reliable:
            continue
        date = project.photos[key].date
        peers = sorted(aligned, key=lambda peer: (abs(project.photos[peer].date - date),
                                                  project.alignments[peer].score))
        for peer in peers[:6]:
            if peer in anchor_keys:
                continue
            match = fit(indexed[key], indexed[peer], matcher)
            if match is not None:
                matrix = (homogeneous(project.alignments[peer].matrix) @ homogeneous(match.matrix))[:2]
                project.alignments[key] = Alignment(matrix.tolist(), match.score + 0.65, True)
                break


def coverage(photo: Photo, canvas_size, matrix) -> float:
    width, height = basis_size(photo)
    corners = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float32)
    destination = transform(corners, matrix).astype(np.float32)
    w, h = canvas_size
    canvas = np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype=np.float32)
    area, _ = cv2.intersectConvexConvex(canvas, destination)
    return min(1.0, max(0.0, area / (w * h)))


def photo_coverage(project, key, canvas_size):
    photo = project.photos[key]
    if key not in project.warps:
        return coverage(photo, canvas_size, photo_matrix(project, key))
    mask = photo_geometry(project, key).render(np.ones((64, 64), np.uint8), basis_size(photo),
                                               (0, 0, *canvas_size), (64, 64), cv2.INTER_NEAREST)
    return float(mask.mean())


def needs_alignment_retry(project: Project, key: str) -> bool:
    return (not project.alignments[key].reliable and key not in project.adjustments and key not in project.warps and
            not any(key in marker.observations or key == (marker.reference_photo or project.reference)
                    for marker in project.landmarks))


def retry_difficult_alignments(project: Project, indexed, matcher, progress, cancel):
    pending = [key for key in indexed if needs_alignment_retry(project, key)]
    if not pending:
        return

    # Sample several dates so a burst of near-identical shots cannot crowd out other references.
    peers_by_date = {}
    for key in sorted(indexed, key=lambda item: project.alignments[item].score):
        if project.alignments[key].reliable:
            peers_by_date.setdefault(project.photos[key].date.date(), []).append(key)

    detector = cv2.SIFT_create(nfeatures=1900, contrastThreshold=0.018)
    target_size = basis_size(project.photos[project.reference])

    @lru_cache(maxsize=48)
    def detailed(key):
        sample = indexed[key]
        _, points, descriptors = detect_details(sample.gray, detector)
        return replace(sample, points=points, descriptors=descriptors)

    for number, key in enumerate(pending, 1):
        cancel()
        progress(number, len(pending), "Checking difficult alignments in more detail")
        photo = project.photos[key]
        source = detailed(key)
        width, height = basis_size(photo)
        corners = np.array([[0, 0], [width, 0], [0, height], [width, height]])
        dates = sorted(peers_by_date, key=lambda date: (abs(date - photo.date.date()), date))
        candidates = []
        for day in dates[:6]:
            for peer in peers_by_date[day][:4]:
                cancel()
                match = fit(source, detailed(peer), matcher)
                if match is None or len(np.unique(np.rint(match.source), axis=0)) < 8:
                    continue
                anchor = project.alignments[peer]
                matrix = (homogeneous(anchor.matrix) @ homogeneous(match.matrix))[:2]
                if coverage(photo, target_size, matrix) >= 0.66:
                    score = match.score + 0.65 + 0.14 * anchor.score
                    candidates.append((score, matrix, transform(corners, matrix)))

        # Require two independently registered photos to agree on the whole frame.
        votes = [0] * len(candidates)
        for first, second in combinations(range(len(candidates)), 2):
            differences = candidates[first][2] - candidates[second][2]
            if np.linalg.norm(differences, axis=1).max() <= 8:
                votes[first] += 1
                votes[second] += 1
        if any(votes):
            best = min(range(len(candidates)), key=lambda index: (-votes[index], candidates[index][0]))
            score, matrix, _ = candidates[best]
            project.alignments[key] = Alignment(matrix.tolist(), score, True)


def pair_key(first: str, second: str) -> str:
    return f"{first}/{second}"


def best_route(project, layers, indexed, matcher, progress, cancel):
    canvas_size = basis_size(project.photos[project.reference])
    geometry = {key: photo_geometry(project, key) for layer in layers for key in layer}
    costs = []
    for layer in layers:
        costs.append(np.asarray([
            project.alignments[key].score
            + 4.0 * (1 - photo_coverage(project, key, canvas_size))
            - 0.06 * min(8, math.log1p(indexed[key].sharpness))
            for key in layer
        ]))

    edges = []
    measurements = {}
    pair_layers = list(zip(layers, layers[1:]))
    if project.settings.loop and len(layers) > 1:
        pair_layers.append((layers[-1], layers[0]))
    for index, (first_layer, second_layer) in enumerate(pair_layers, 1):
        cancel()
        progress(index, len(pair_layers), "Choosing the smoothest sequence")
        edge_cost = np.empty((len(first_layer), len(second_layer)))
        for i, first in enumerate(first_layer):
            for j, second in enumerate(second_layer):
                match = fit(indexed[first], indexed[second], matcher)
                if match is None:
                    similarity = float(indexed[first].signature @ indexed[second].signature)
                    edge_cost[i, j] = 0.8 + 0.5 * (1.0 - similarity)
                    continue
                differences = geometry[first].forward(match.source) - geometry[second].forward(match.target)
                error = float(np.median(np.linalg.norm(differences, axis=1)))
                measurements[pair_key(first, second)] = error
                edge_cost[i, j] = min(error / 3.5, 6.0)
        edges.append(edge_cost)

    looping = len(edges) == len(layers)
    starts = range(len(layers[0])) if looping else (None,)
    best_score = math.inf
    best_indices = []
    for start in starts:
        cumulative = costs[0].copy()
        if start is not None:
            cumulative[:] = math.inf
            cumulative[start] = costs[0][start]
        links = []
        for cost, edge in zip(costs[1:], edges):
            paths = cumulative[:, None] + edge
            choices = np.argmin(paths, axis=0)
            links.append(choices)
            cumulative = paths[choices, np.arange(len(cost))] + cost
        if start is not None:
            cumulative += edges[-1][:, start]
        last = int(np.argmin(cumulative))
        if cumulative[last] < best_score:
            best_score = cumulative[last]
            indices = [last]
            for link in reversed(links):
                indices.append(int(link[indices[-1]]))
            best_indices = list(reversed(indices))
    route = [layer[index] for layer, index in zip(layers, best_indices)]
    project.pair_errors.update(measurements)
    return route


def prepare(project: Project, progress, cancel):
    groups = group_photos(project)
    if not groups:
        raise ValueError("Add some photos before generating a preview.")
    detector = cv2.SIFT_create(nfeatures=650, contrastThreshold=0.025)
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    indexed = {}
    for number, photo in enumerate(project.photos.values(), 1):
        cancel()
        progress(number, len(project.photos), "Finding details in the photos")
        indexed[photo.key] = features(photo, detector)

    register(project, groups, indexed, matcher, progress, cancel)
    retry_difficult_alignments(project, indexed, matcher, progress, cancel)
    scenes = project.scenes()
    layer_groups, layers = [], []
    for key, photos in groups.items():
        existing = scenes.get(key)
        available = {photo.key for photo in photos}
        if existing and existing.photo in available and existing.skipped:
            continue
        if existing and existing.photo in available and existing.fixed:
            candidates = [existing.photo]
        else:
            ranked = sorted(available, key=lambda item: (
                project.alignments[item].score - min(math.log1p(indexed[item].sharpness), 8) * 0.06,
                item,
            ))
            candidates = ranked[:12]
        layer_groups.append(key)
        layers.append(candidates)
    if layers:
        for group, photo in zip(layer_groups, best_route(project, layers, indexed, matcher, progress, cancel)):
            scenes[group] = Scene(photo, fixed=True)
    project.sequences[project.settings.grouping] = {
        key: scenes[key] for key in groups if key in scenes
    }
    project.alignment_version = ALIGNMENT_VERSION
    return project
