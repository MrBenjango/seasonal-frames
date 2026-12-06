# SPDX-License-Identifier: GPL-3.0-only
"""Move an editable project between computers as one self-contained ZIP."""

from copy import deepcopy
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
import time
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, is_zipfile

from project import PROJECT_FILE, load, save


def _relative(name):
    path = PurePosixPath(name)
    reserved = r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])(\..*)?"
    if (not path.parts or "\\" in name or path.is_absolute() or ".." in path.parts
            or any(re.search(r'[<>:"|?*\x00-\x1f]', part) or part.endswith((".", " "))
                   or re.fullmatch(reserved, part, re.I) for part in path.parts)):
        raise ValueError("The project ZIP contains an invalid file path.")
    return path


def _finish_import(folder, destination, cancel):
    # Windows indexing or image scanning may briefly hold a newly unpacked photo.
    for attempt in range(7):
        cancel()
        try:
            os.rename(folder, destination)
            return
        except PermissionError:
            if attempt == 6:
                raise
            time.sleep(.1 * 2 ** attempt)


def export_bundle(project, destination, progress, cancel, *, extras=None):
    """Export a snapshot; never change the open project's paths or edits."""
    destination = Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{uuid4().hex}.project-zip")
    try:
        with tempfile.TemporaryDirectory(prefix="seasonal-share-") as scratch:
            cancel()
            progress(0, 0, "Collecting project photos and edits")
            folder = Path(scratch)
            save(deepcopy(project), folder)
            files = [(item.relative_to(folder).as_posix(), item)
                     for item in sorted(folder.rglob("*")) if item.is_file()]
            used = {name.casefold() for name, _ in files}
            for name, source in (extras or {}).items():
                relative = _relative(name)
                if relative.parts[0].casefold() == "photos" or name.casefold() in used:
                    raise ValueError("An extra file would replace a project file.")
                used.add(name.casefold())
                files.append((str(relative), Path(source)))
            with ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=1) as archive:
                for index, (name, source) in enumerate(files, 1):
                    cancel()
                    progress(index, len(files), "Packing project ZIP")
                    archive.write(source, name)
            cancel()
            with ZipFile(temporary) as archive:
                if archive.testzip() is not None:
                    raise ValueError("The project ZIP could not be verified.")
            cancel()
            os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def import_bundle(archive_path, parent, progress, cancel):
    """Unpack into a new folder and reopen using only its local Photos folder."""
    archive_path, parent = Path(archive_path).resolve(), Path(parent).resolve()
    if not is_zipfile(archive_path):
        raise ValueError("This file is not a valid project ZIP.")
    parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive_path) as archive:
        entries = []
        seen = set()
        for item in archive.infolist():
            relative = _relative(item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("The project ZIP contains a linked file.")
            if item.is_dir():
                continue
            normal = str(relative).casefold()
            if normal in seen:
                raise ValueError("The project ZIP contains duplicate file paths.")
            seen.add(normal)
            entries.append((item, relative))
        manifests = [path for _, path in entries if path.suffix.lower() == ".seasons"]
        if len(manifests) != 1:
            raise ValueError("Choose a project ZIP containing one .seasons file and its Photos folder.")
        manifest = manifests[0]
        prefix = manifest.parent
        if any(not path.is_relative_to(prefix) for _, path in entries):
            raise ValueError("Keep the project and its photos together in one ZIP folder.")
        # A fresh folder avoids merging into or replacing another saved project.
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", archive_path.stem).strip(" .")[:100]
        if not name or re.fullmatch(r"(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\..*)?", name, re.I):
            name = "Seasonal project"
        destination = parent / name
        suffix = 2
        while destination.exists():
            destination = parent / f"{name} ({suffix})"
            suffix += 1
        with tempfile.TemporaryDirectory(prefix=".seasonal-unpack-", dir=parent, ignore_cleanup_errors=True) as scratch:
            folder = Path(scratch).resolve()
            for index, (item, relative) in enumerate(entries, 1):
                cancel()
                progress(index, len(entries), "Unpacking project photos and edits")
                target = folder / Path(*relative.relative_to(prefix).parts)
                if not target.resolve().is_relative_to(folder):
                    raise ValueError("The project ZIP contains an invalid file path.")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open("wb") as output:
                    while chunk := source.read(1024 * 1024):
                        cancel()
                        output.write(chunk)
            cancel()
            load(folder / manifest.name)
            cancel()
            progress(len(entries), len(entries), "Finishing project")
            _finish_import(folder, destination, cancel)
    return load(destination / manifest.name)
