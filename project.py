# SPDX-License-Identifier: GPL-3.0-only
"""Portable project storage and date grouping."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import shutil
from uuid import uuid4

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

SUFFIXES = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp", ".tif", ".tiff", ".bmp", ".avif"}
GROUPINGS = ("Daily", "Weekly", "Monthly", "Yearly", "By visit")
PROJECT_FILE = "Seasonal Frames.seasons"


@dataclass
class Photo:
    key: str
    path: str
    name: str
    taken: str
    date_source: str
    width: int
    height: int

    @property
    def date(self) -> datetime:
        return datetime.fromisoformat(self.taken)


@dataclass
class Settings:
    grouping: str = "Monthly"
    fade: float = 3.0
    day: bool = False
    month: bool = True
    year: bool = True
    fade_in: bool = False
    fade_out: bool = False
    loop: bool = False
    hold: float = 0.0


@dataclass
class Alignment:
    matrix: list[list[float]]
    score: float
    reliable: bool


@dataclass
class Scene:
    photo: str
    skipped: bool = False
    fixed: bool = False


@dataclass
class Adjustment:
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    scale: float = 1.0


@dataclass
class Warp:
    corners: list[list[float]] = field(default_factory=list)
    pins: list[list[float]] = field(default_factory=list)


@dataclass
class Landmark:
    x: float
    y: float
    observations: dict[str, list[float]] = field(default_factory=dict)
    reference_photo: str = ""
    hidden: list[str] = field(default_factory=list)


@dataclass
class Project:
    name: str = "Untitled project"
    photos: dict[str, Photo] = field(default_factory=dict)
    settings: Settings = field(default_factory=Settings)
    alignments: dict[str, Alignment] = field(default_factory=dict)
    adjustments: dict[str, Adjustment] = field(default_factory=dict)
    sequences: dict[str, dict[str, Scene]] = field(default_factory=dict)
    reference: str = ""
    folder: Path | None = None
    pair_errors: dict[str, float] = field(default_factory=dict)
    transition_durations: dict[str, dict[str, float]] = field(default_factory=dict)
    landmarks: list[Landmark] = field(default_factory=list)
    landmark_reference: str = ""
    alignment_version: int = 1
    warps: dict[str, Warp] = field(default_factory=dict)

    def scenes(self) -> dict[str, Scene]:
        return self.sequences.setdefault(self.settings.grouping, {})

    def fades(self) -> dict[str, float]:
        return self.transition_durations.setdefault(self.settings.grouping, {})


def transition_key(first: str, second: str) -> str:
    return f"{first}/{second}"


def image_at(photo: Photo, max_edge: int | None = None) -> Image.Image:
    with Image.open(photo.path) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    if max_edge is not None:
        image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return image


def capture_date(image: Image.Image, path: Path) -> tuple[datetime, str]:
    exif = image.getexif()
    exif_section = exif.get_ifd(34665)
    for tag in (36867, 36868, 306):
        value = exif_section.get(tag) or exif.get(tag)
        if isinstance(value, bytes):
            value = value.decode("ascii", "ignore")
        if value:
            try:
                return datetime.strptime(str(value).strip("\0 "), "%Y:%m:%d %H:%M:%S"), "capture"
            except ValueError:
                continue
    return datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0), "file"


def import_photos(paths, known, progress):
    files = set()
    for supplied in paths:
        path = Path(supplied).resolve()
        if path.is_dir():
            files.update(item for item in path.rglob("*") if item.suffix.lower() in SUFFIXES and item.is_file())
        elif path.suffix.lower() in SUFFIXES:
            files.add(path)
    photos = {}
    failures = []
    duplicates = 0
    for index, path in enumerate(sorted(files), 1):
        progress(index, len(files), "Reading capture dates")
        try:
            with path.open("rb") as source:
                checksum = sha256()
                while chunk := source.read(1024 * 1024):
                    checksum.update(chunk)
            key = checksum.hexdigest()
            if key in known or key in photos:
                duplicates += 1
                continue
            with Image.open(path) as image:
                taken, date_source = capture_date(image, path)
                width, height = ImageOps.exif_transpose(image).size
            photos[key] = Photo(key, str(path), path.name, taken.isoformat(), date_source, width, height)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            failures.append(f"{path.name}: {error}")
    return photos, failures, duplicates


def group_photos(project: Project) -> dict[str, list[Photo]]:
    photos = sorted(project.photos.values(), key=lambda photo: (photo.taken, photo.key))
    grouped: dict[str, list[Photo]] = {}
    previous = None
    visit_key = ""
    for photo in photos:
        date = photo.date
        match project.settings.grouping:
            case "Daily":
                key = date.date().isoformat()
            case "Weekly":
                key = (date.date() - timedelta(days=date.weekday())).isoformat()
            case "Yearly":
                key = str(date.year)
            case "By visit":
                if previous is None or date - previous > timedelta(hours=2):
                    visit_key = photo.taken
                key = visit_key
            case _:
                key = date.strftime("%Y-%m")
        grouped.setdefault(key, []).append(photo)
        previous = date
    return grouped


def group_title(key: str, grouping: str) -> str:
    if grouping == "Yearly":
        return key
    if grouping == "Monthly":
        return datetime.fromisoformat(key + "-01").strftime("%B %Y")
    date = datetime.fromisoformat(key)
    prefix = "Week of " if grouping == "Weekly" else ""
    suffix = date.strftime(" · %H:%M") if grouping == "By visit" else ""
    return f"{prefix}{date.day} {date:%b %Y}{suffix}"


def save(project: Project, folder: Path) -> Path:
    folder = folder.resolve()
    photos_folder = folder / "Photos"
    photos_folder.mkdir(parents=True, exist_ok=True)
    stored = {}
    for key, photo in project.photos.items():
        source = Path(photo.path)
        destination = photos_folder / f"{key}{source.suffix.lower()}"
        if source.resolve() != destination.resolve() and not destination.is_file():
            temporary = destination.with_name(f".{uuid4().hex}.import")
            try:
                shutil.copy2(source, temporary)
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        if not destination.is_file():
            raise FileNotFoundError(destination)
        stored[key] = {**asdict(photo), "path": destination.relative_to(folder).as_posix()}

    manifest = {
        "version": 2 if project.warps else 1,
        "name": project.name,
        "settings": asdict(project.settings),
        "photos": stored,
        "reference": project.reference,
        "alignments": {key: asdict(item) for key, item in project.alignments.items()},
        "adjustments": {key: asdict(item) for key, item in project.adjustments.items()},
        "sequences": {
            grouping: {key: asdict(item) for key, item in scenes.items()}
            for grouping, scenes in project.sequences.items()
        },
        "pair_errors": project.pair_errors,
        "transition_durations": project.transition_durations,
        "landmarks": [asdict(item) for item in project.landmarks],
        "landmark_reference": project.landmark_reference,
        "alignment_version": project.alignment_version,
    }
    if project.warps:
        manifest["warps"] = {key: asdict(warp) for key, warp in project.warps.items()}
    target = folder / PROJECT_FILE
    temporary = folder / f".{uuid4().hex}.project"
    try:
        temporary.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    for key, photo in project.photos.items():
        photo.path = str(folder / stored[key]["path"])
    project.folder = folder
    return target


def load(path: Path) -> Project:
    folder = path.resolve().parent
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") not in (1, 2):
        raise ValueError("This project file version is unsupported.")
    photos = {}
    for key, item in data["photos"].items():
        resolved = (folder / item["path"]).resolve()
        if not resolved.is_relative_to((folder / "Photos").resolve()):
            raise ValueError("A photo path points outside the project's Photos folder.")
        if not resolved.is_file():
            raise FileNotFoundError(f"The project's copy of {item['name']} is missing.")
        photos[key] = Photo(**{**item, "path": str(resolved)})
    settings = Settings(**data["settings"])
    if (settings.grouping not in GROUPINGS or not 0.25 <= settings.fade <= 30
            or not 0 <= settings.hold <= 60):
        raise ValueError("The project has invalid video settings.")
    transition_durations = data.get("transition_durations", {})
    for grouping, durations in transition_durations.items():
        if grouping not in GROUPINGS or any(not 0.25 <= value <= 30 for value in durations.values()):
            raise ValueError("The project has an invalid transition duration.")
    landmarks = [Landmark(**item) for item in data.get("landmarks", [])]
    for marker in landmarks:
        if not math.isfinite(marker.x) or not math.isfinite(marker.y):
            raise ValueError("The project has an invalid alignment marker.")
        if any(len(point) != 2 or not all(map(math.isfinite, point)) for point in marker.observations.values()):
            raise ValueError("The project has an invalid alignment marker match.")
    project = Project(
        name=data["name"],
        photos=photos,
        settings=settings,
        alignments={key: Alignment(**item) for key, item in data["alignments"].items()},
        adjustments={key: Adjustment(**item) for key, item in data["adjustments"].items()},
        sequences={
            grouping: {key: Scene(**item) for key, item in scenes.items()}
            for grouping, scenes in data["sequences"].items()
        },
        reference=data["reference"],
        folder=folder,
        pair_errors=data.get("pair_errors", {}),
        transition_durations=transition_durations,
        landmarks=landmarks,
        landmark_reference=data.get("landmark_reference", ""),
        alignment_version=data.get("alignment_version", 1),
    )
    if data.get("warps"):
        from alignment import photo_geometry
        from warping import MAX_PINS

        for key, item in data["warps"].items():
            warp = Warp(**item)
            if (key not in project.alignments or len(warp.corners) not in (0, 4)
                    or len(warp.pins) > MAX_PINS
                    or any(len(pair) != 2 or not all(map(math.isfinite, pair)) for pair in warp.corners)
                    or any(len(pin) != 4 or not all(map(math.isfinite, pin)) for pin in warp.pins)):
                raise ValueError("The project has an invalid photo warp.")
            photo_geometry(project, key, warp=warp)
            project.warps[key] = warp
    return project
