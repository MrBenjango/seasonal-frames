# SPDX-License-Identifier: GPL-3.0-only
"""Collect intact upstream licence notices from the matching source archives.

This does not by itself certify a Windows binary release. Supply the archives,
build recipes and audit record as well, and validate the actual final runtime.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile


ARCHIVES = (
    "qt-everywhere-src-6.12.0.tar.xz",
    "pyside-setup-everywhere-src-6.12.0.tar.xz",
    "pillow-heif-v1.8.1-full-source.tar.gz",
    "libheif-1.23.6-release.tar.gz",
    "libde265-1.1.3-release.tar.gz",
    "x265-4.3-release.tar.gz",
    "ffmpeg-9.0.2.tar.xz",
    "x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.gz",
)


def collect(sources, output):
    output.mkdir(parents=True, exist_ok=False)
    records = []
    for filename in ARCHIVES:
        archive_path = sources / filename
        notice_count = 0
        with tarfile.open(archive_path, mode="r|*") as archive:
            for member in archive:
                name = PurePosixPath(member.name)
                leaf = name.name.casefold()
                is_notice = any(word in leaf for word in ("licens", "licenc", "copying", "copyright"))
                is_notice |= leaf.startswith("notice") or leaf == "qt_attribution.json"
                if not member.isfile() or not is_notice:
                    continue
                if name.is_absolute() or ".." in name.parts:
                    raise ValueError(f"Unsafe archive member: {member.name}")
                destination = output / "upstream" / Path(*name.parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.extractfile(member).read())
                notice_count += 1
        records.append({"file": filename, "sha256": sha256(archive_path.read_bytes()).hexdigest(),
                        "notice_files": notice_count})
        print(f"{filename}: retained {notice_count} notices", flush=True)
    (output / "SOURCE-ARCHIVE-HASHES.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    collect(args.sources, args.output)
