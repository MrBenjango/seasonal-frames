# SPDX-License-Identifier: GPL-3.0-only
"""Build a portable bundle around CPython's signed Windows GUI executable."""

import argparse
from hashlib import sha256
from pathlib import Path
import shutil
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

SOURCE = Path(__file__).resolve().parent
RUNTIME = "python-3.12.10-embed-amd64.zip"
RUNTIME_URL = f"https://www.python.org/ftp/python/3.12.10/{RUNTIME}"
RUNTIME_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
APP_FILES = ("alignment.py", "edge_editor.py", "jobs.py", "landmarks.py", "main.py", "project.py", "project_bundle.py", "video.py",
             "warp_editor.py", "warping.py", "widgets.py")
LIBRARIES = (
    "PySide6", "pyside6_essentials-*.dist-info", "shiboken6", "shiboken6-*.dist-info",
    "numpy", "numpy.libs", "numpy-*.dist-info", "cv2", "opencv_python_headless-*.dist-info",
    "PIL", "pillow.libs", "pillow-*.dist-info", "pillow_heif", "pillow_heif-*.dist-info",
    "_pillow_heif*.pyd", "imageio_ffmpeg", "imageio_ffmpeg-*.dist-info",
    "libde265-*.dll", "libgcc_s_seh-*.dll", "libheif-*.dll", "libstdc++-*.dll",
    "libwinpthread-*.dll", "libx265-*.dll",
)
SOURCE_FILES = (*APP_FILES, "package_portable.py", "requirements.txt", "smoke.py",
                "test_project_bundle.py", "test_warp_limits.py", ".gitignore", "LICENSE", "README.md", "AUTHORS.md",
                "COPYRIGHT.md", "CONTRIBUTING.md", "SECURITY.md", "CHANGELOG.md", "BUILDING.md",
                "THIRD_PARTY_NOTICES.md", "RELEASE_CHECKLIST.md")
STARTUP = '''"""Launch the packaged photo editor from CPython's GUI host."""
import os
from pathlib import Path
import sys

if Path(sys.executable).name.casefold() == "seasonal frames.exe":
    root = Path(sys.executable).resolve().parent
    library_path = os.add_dll_directory(str(root / "_libraries"))
    try:
        from main import main
        sys.argv = [sys.executable]
        code = main()
    except Exception as error:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(error), "Seasonal Frames could not start", 0x10)
        code = 1
    os._exit(code)
'''


def resolve_runtime(path):
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(RUNTIME_URL, timeout=60) as response:
            data = response.read()
        if sha256(data).hexdigest() != RUNTIME_SHA256:
            raise ValueError("The downloaded Python runtime failed checksum verification.")
        path.write_bytes(data)
    elif sha256(path.read_bytes()).hexdigest() != RUNTIME_SHA256:
        raise ValueError("The local Python runtime failed checksum verification.")
    return path


def stage(bundle, runtime_path, dependencies):
    libraries = bundle / "_libraries"
    code = bundle / "_app"
    libraries.mkdir(parents=True, exist_ok=True)
    code.mkdir(exist_ok=True)
    with ZipFile(runtime_path) as runtime:
        for name in runtime.namelist():
            if Path(name).name != name or name in ("python.exe", "python312._pth"):
                continue
            target = "Seasonal Frames.exe" if name == "pythonw.exe" else name
            (bundle / target).write_bytes(runtime.read(name))
    (bundle / "python312._pth").write_text(
        "python312.zip\n.\n_app\n_libraries\nimport site\n", encoding="ascii"
    )
    for filename in APP_FILES:
        shutil.copy2(Path(__file__).with_name(filename), code)
    (code / "sitecustomize.py").write_text(STARTUP, encoding="utf-8")
    for pattern in LIBRARIES:
        for source in dependencies.glob(pattern):
            destination = libraries / source.name
            if source.is_dir():
                shutil.copytree(source, destination, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("__pycache__", "include", "*.pyi", "*.pdb", "*.obj"))
            else:
                shutil.copy2(source, destination)
    stage_notices(bundle)
    return bundle


def source_files():
    files = [SOURCE / name for name in SOURCE_FILES]
    for directory in ("LICENSES", "docs", "examples", "tools", ".github"):
        files.extend(path for path in (SOURCE / directory).rglob("*")
                     if path.is_file() and "__pycache__" not in path.parts)
    return sorted(files)


def stage_notices(bundle):
    """Retain application source/notices; dependency sources need a separate audit."""
    documents = bundle / "Source-and-notices"
    for path in source_files():
        destination = documents / path.relative_to(SOURCE)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    shutil.copy2(SOURCE / "LICENSE", bundle / "COPYING.GPL-3.0.txt")
    (bundle / "READ-ME-FIRST.txt").write_text(
        "Seasonal Frames - extract this entire folder and open Seasonal Frames.exe.\n\n"
        "Concept and testing: Benji (@MrBenjango). Example photography: Wren Martin.\n"
        "Initial implementation generated using OpenAI Codex/ChatGPT.\n"
        "Original application code: GNU GPL version 3; see COPYING.GPL-3.0.txt.\n"
        "Source, build instructions and notices: Source-and-notices/README.md.\n"
        "Third-party components retain their own licences. Python's licence is LICENSE.txt.\n"
        "This is a development bundle until the public binary source-availability checks\n"
        "in Source-and-notices/RELEASE_CHECKLIST.md have been completed.\n",
        encoding="utf-8",
    )


def make_zip(bundle, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in bundle.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    with ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=3) as archive:
        for path in files:
            archive.write(path, path.relative_to(bundle.parent))
    with ZipFile(destination) as archive:
        failed = archive.testzip()
        if failed:
            raise OSError(f"Archive did not validate at {failed}")
    print(f"Verified {len(files):,} files in a {destination.stat().st_size / 1024**2:.0f} MiB ZIP.")


def main():
    parser = argparse.ArgumentParser(description="Build the portable Windows x64 app.")
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--dependencies", type=Path)
    parser.add_argument("--build-dir", type=Path, default=SOURCE / "build")
    parser.add_argument("--output", type=Path, default=SOURCE / "dist" / "Seasonal Frames.zip")
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args()
    dependencies = args.dependencies
    if dependencies is None:
        from PIL import Image
        dependencies = Path(Image.__file__).resolve().parent.parent
    required = ("PySide6", "shiboken6", "cv2", "numpy", "PIL", "pillow_heif", "imageio_ffmpeg")
    missing = [item for item in required if not (dependencies / item).is_dir()]
    if missing:
        raise ValueError(f"Install the packages in requirements.txt before building. Missing {', '.join(missing)}.")
    runtime = resolve_runtime(args.runtime or args.build_dir / RUNTIME)
    bundle = stage(args.build_dir / "Seasonal Frames", runtime, dependencies)
    print("Portable application staged.")
    if not args.stage_only:
        make_zip(bundle, args.output)


if __name__ == "__main__":
    main()
