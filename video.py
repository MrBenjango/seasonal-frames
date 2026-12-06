# SPDX-License-Identifier: GPL-3.0-only
"""Shared frame rendering for playback and MP4 export."""

from __future__ import annotations

from bisect import bisect_right
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
import calendar
import math
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from alignment import basis_size, pair_key, photo_coverage, photo_geometry
from project import Adjustment, Project, group_photos, image_at, transition_key


@dataclass(frozen=True)
class Clip:
    start: float
    end: float
    first: str | None
    second: str | None
    first_group: str | None
    second_group: str | None
    check: bool = False


class Timeline:
    def __init__(self, project: Project):
        groups = group_photos(project)
        self.clips: list[Clip] = []
        self.duration = 0.0
        scenes = project.scenes()
        selected = [(key, scenes[key].photo) for key in groups if key in scenes and not scenes[key].skipped]
        self.keys = list(dict.fromkeys(photo for _, photo in selected))
        if not selected:
            return
        size = basis_size(project.photos[project.reference])

        def add(first, second, duration):
            if duration <= 0:
                return
            left_group, left = first
            right_group, right = second
            questionable = False
            if left and right and left != right:
                for key in (left, right):
                    automatic = project.alignments[key]
                    if (not automatic.reliable and key not in project.adjustments and key not in project.warps) or (
                        photo_coverage(project, key, size) < 0.66
                    ):
                        questionable = True
                if all(key not in project.adjustments and key not in project.warps for key in (left, right)):
                    questionable |= project.pair_errors.get(pair_key(left, right), 0.0) > 5.0
            end = self.duration + duration
            self.clips.append(Clip(self.duration, end, left, right, left_group, right_group, questionable))
            self.duration = end

        def fade_between(first, second):
            key = transition_key(first[0], second[0])
            add(first, second, fades.get(key, settings.fade))

        settings = project.settings
        fades = project.fades()
        black = None, None
        if settings.fade_in and not settings.loop:
            add(black, selected[0], settings.fade)
        for first, second in zip(selected, selected[1:]):
            add(first, first, settings.hold)
            fade_between(first, second)
        last = selected[-1]
        if settings.loop and len(selected) > 1:
            add(last, last, settings.hold)
            fade_between(last, selected[0])
        else:
            add(last, last, settings.hold or settings.fade)
        if settings.fade_out and not settings.loop:
            add(last, black, settings.fade)
        self.ends = [clip.end for clip in self.clips]

    def at(self, seconds: float) -> tuple[Clip, float]:
        index = min(bisect_right(self.ends, seconds), len(self.clips) - 1)
        clip = self.clips[index]
        return clip, min(1, max(0, (seconds - clip.start) / (clip.end - clip.start)))


def shared_crop(project: Project, keys) -> tuple[float, float, float, float]:
    width, height = basis_size(project.photos[project.reference])
    grid = 144
    valid = np.full((grid, grid), 255, dtype=np.uint8)
    full = valid.copy()
    for key in keys:
        warped = photo_geometry(project, key).render(full, basis_size(project.photos[key]),
                                                    (0, 0, width, height), (grid, grid), cv2.INTER_NEAREST)
        cv2.bitwise_and(valid, warped, dst=valid)
    low, high = 1, grid - 1
    center = None
    best = 0
    while low <= high:
        length = (low + high) // 2
        mask = cv2.erode(valid, np.ones((length, length), dtype=np.uint8),
                         borderType=cv2.BORDER_CONSTANT, borderValue=0)
        rows, columns = np.nonzero(mask)
        if len(rows):
            closest = np.argmin((rows - grid / 2) ** 2 + (columns - grid / 2) ** 2)
            center = float(columns[closest]), float(rows[closest])
            best = length
            low = length + 1
        else:
            high = length - 1
    if center is None:
        return 0, 0, width, height
    side = max(float(best - 3), grid * 0.70)
    if best >= grid - 1 and np.all(valid):
        return 0, 0, width, height
    x = min(max(center[0] - side / 2, 0), grid - side)
    y = min(max(center[1] - side / 2, 0), grid - side)
    return x * width / grid, y * height / grid, side * width / grid, side * height / grid


def output_size(crop, max_width: int, max_height: int) -> tuple[int, int]:
    _, _, w, h = crop
    factor = min(max_width / w, max_height / h)
    return max(2, round(w * factor / 2) * 2), max(2, round(h * factor / 2) * 2)


def aligned_image(project, key, crop, size, adjustment: Adjustment | None = None, quality="preview", image=None, *, warp=None):
    photo = project.photos[key]
    if image is None:
        image = image_at(photo, None if quality == "export" else max(size) * 2)
    return photo_geometry(project, key, adjustment, warp).render(np.asarray(image), basis_size(photo), crop, size)


class Renderer:
    def __init__(self, project: Project, size, crop=None, quality="preview", cache_size=6):
        self.project = project
        self.timeline = Timeline(project)
        self.crop = crop or shared_crop(project, self.timeline.keys)
        self.size = size
        self.black = np.zeros((size[1], size[0], 3), np.uint8)
        font_file = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf"
        font_size = max(11, round(min(size) * 0.032))
        try:
            self.font = ImageFont.truetype(str(font_file), font_size)
        except OSError:
            self.font = ImageFont.load_default(font_size)
        self.quality = quality
        self.cache_size = cache_size
        self.image = lru_cache(maxsize=cache_size)(self._image)
        self.badge = lru_cache(maxsize=40)(self._badge)

    def _image(self, key):
        return self.black if key is None else aligned_image(self.project, key, self.crop, self.size, quality=self.quality)

    def _badge(self, key):
        date = self.project.photos[key].date
        options = self.project.settings
        measure = self.font.getlength
        fields = []
        if options.day:
            fields.append((str(date.day).zfill(2), max(measure(f"{day:02}") for day in range(1, 32))))
        if options.month:
            fields.append((calendar.month_name[date.month], max(measure(name) for name in calendar.month_name[1:])))
        if options.year:
            fields.append((str(date.year), max(measure(str(photo.date.year)) for photo in self.project.photos.values())))
        if not fields:
            return None
        space = max(5, round(self.font.size * 0.33))
        padding = round(self.font.size * 0.44)
        ascent, descent = self.font.getmetrics()
        height = ascent + descent + padding
        width = math.ceil(sum(cell for _, cell in fields) + space * (len(fields) - 1) + 2 * padding)
        label = Image.new("RGBA", (width, height))
        draw = ImageDraw.Draw(label)
        draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=max(2, padding // 2), fill=(16, 18, 20, 177))
        x = padding
        for text, advance in fields:
            draw.text((x, padding // 2), text, font=self.font, fill="white")
            x += advance + space
        return np.asarray(label)

    def frame(self, seconds: float) -> np.ndarray:
        clip, mix = self.timeline.at(seconds)
        if clip.first == clip.second or mix <= 0:
            frame = self.image(clip.first).copy()
        elif mix >= 1:
            frame = self.image(clip.second).copy()
        else:
            frame = cv2.addWeighted(self.image(clip.first), 1 - mix, self.image(clip.second), mix, 0)
        key = (clip.first if mix < 0.5 else clip.second) if clip.first and clip.second else clip.first or clip.second
        badge = self.badge(key)
        if badge is None:
            return frame
        opacity = mix if clip.first is None else 1 - mix if clip.second is None else 1.0
        h, w = badge.shape[:2]
        margin = max(6, round(min(self.size) * 0.037))
        if w + 2 * margin > self.size[0] or h + 2 * margin > self.size[1]:
            return frame
        region = frame[-h - margin:-margin, margin:w + margin]
        alpha = badge[:, :, 3:] * (opacity / 255)
        region[:] = badge[:, :, :3] * alpha + region * (1 - alpha)
        return frame


def export_renderer(project, crop, max_size, repeat=False):
    standard = max(2, round(max_size * 1080 / 1920 / 2) * 2)
    limits = (max_size, standard) if crop[2] >= crop[3] else (standard, max_size)
    size = output_size(crop, *limits)
    # Both passes can reuse the warped photos, with a bounded memory budget.
    cache_size = min(40, max(6, (96 * 1024**2) // (size[0] * size[1] * 3))) if repeat else 6
    return Renderer(project, size, crop, quality="export", cache_size=cache_size)


def encode_frames(renderer, total, fps, options, progress, cancel):
    width, height = renderer.size
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps),
        "-i", "pipe:0", "-an", "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", *options,
    ]
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            for number in range(total):
                cancel()
                if number % max(1, fps // 3) == 0:
                    progress(number)
                process.stdin.write(renderer.frame(number / fps).tobytes())
            process.stdin.close()
            while process.poll() is None:
                cancel()
                try:
                    process.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    continue
        except (BrokenPipeError, OSError) as error:
            log.seek(0)
            detail = log.read().decode("utf-8", "replace").strip()
            raise RuntimeError(detail or str(error)) from error
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            with suppress(OSError):
                process.stdin.close()
        if process.returncode:
            log.seek(0)
            raise RuntimeError(log.read().decode("utf-8", "replace").strip() or "The encoder could not create the video.")


def encode_with_limit(project, crop, temporary, total, fps, max_size, max_bytes, progress, cancel):
    # Reserve room for the MP4 header, sample table and encoder variation.
    allowance = max_bytes - max(4096 + total * 12, math.ceil(max_bytes * .025))
    if allowance <= 0:
        raise ValueError("The file size limit is too low for this video. Set a higher limit.")
    bitrate = max(1000, min(50_000_000, allowance * 8 * fps // total))
    with tempfile.TemporaryDirectory(prefix="seasonal-mp4-", dir=temporary.parent) as folder:
        for attempt in range(3):
            # Use a smaller frame when the bit budget would heavily compress a larger one.
            long_edge = min(max_size, max(192, round(1920 * math.sqrt(bitrate / 3_000_000))))
            renderer = export_renderer(project, crop, long_edge, repeat=True)
            stats = str(Path(folder) / f"pass-{attempt}")
            rate = ["-b:v", str(bitrate), "-passlogfile", stats]
            analysis = "Analyzing MP4 for file size" if attempt == 0 else "Adjusting MP4 to fit the file size"
            encode_frames(renderer, total, fps, [*rate, "-pass", "1", "-f", "null", os.devnull],
                          lambda number: progress(number, total * 2, analysis), cancel)
            encode_frames(renderer, total, fps, [*rate, "-pass", "2", "-movflags", "+faststart", str(temporary)],
                          lambda number: progress(total + number, total * 2, "Encoding MP4"), cancel)
            actual = temporary.stat().st_size
            if actual <= max_bytes:
                return
            lower = max(1000, int(bitrate * min(.90, max_bytes / actual * .94)))
            if lower == bitrate:
                break
            bitrate = lower
    raise ValueError("The complete video could not fit within the file size limit. Set a higher limit.")


def export(project: Project, path: Path, progress, cancel, fps=30, max_size=1920, *, max_bytes=None):
    timeline = Timeline(project)
    if not timeline.keys:
        raise ValueError("Include at least one photo before exporting.")
    if max_bytes is not None and max_bytes <= 0:
        raise ValueError("Enter a positive MP4 file size limit.")
    crop = shared_crop(project, timeline.keys)
    total = round(timeline.duration * fps)
    temporary = path.with_name(f".{uuid4().hex}.mp4")
    try:
        if max_bytes is None:
            renderer = export_renderer(project, crop, max_size)
            encode_frames(renderer, total, fps, ["-crf", "18", "-movflags", "+faststart", str(temporary)],
                          lambda number: progress(number, total, "Exporting MP4"), cancel)
        else:
            encode_with_limit(project, crop, temporary, total, fps, max_size, max_bytes, progress, cancel)
        cancel()
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    steps = total * 2 if max_bytes is not None else total
    progress(steps, steps, "MP4 exported")
    return path
