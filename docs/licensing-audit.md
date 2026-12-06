# Windows release licensing audit

Status on 6 December 2026: source materials and notices collected; replacement
encoder built; public Windows release still pending a permitted Windows test
and final package assembly. This document is not a statement that the existing
v1.2 Windows download has passed the new audit.

## Collected corresponding-source materials

| Component | Exact source and build material |
| --- | --- |
| Qt 6.12.0 | Official `qt-everywhere-src-6.12.0.tar.xz`, including the Qt modules, their third-party sources, licences and CMake build system. SHA-256 `98ff4f44bac6ec3e1e62ee2a4316ae0e3d15badb015d753cc0268a20db52f165`, checked against the official Qt mirror metadata. |
| PySide6 / Shiboken 6.12.0 | Official `pyside-setup-everywhere-src-6.12.0.tar.xz`, including wheel build/packaging scripts and open-source licence texts. SHA-256 `099c1a597cf33c1b000e11cf68a0b82d216fb802bf81726efc720394f10c7751`, checked against official Qt mirror metadata. |
| pillow-heif 1.8.1 | PyPI sdist and full tagged upstream source, including `.github/workflows/wheels.yml`, its Windows MSYS2 recipe, `setup.py`, `pyproject.toml` and dependency build scripts. |
| libheif 1.23.6 | Official release tarball, SHA-256 `4484346dc5995319dbc11e3a1c35d0a2ec46511ce370900869337fd2c7033125`; this matches the bundled wheel's Windows PKGBUILD. |
| libde265 1.1.3 | Official release tarball, SHA-256 `554228bd17788c99a7e63b37ab5634722190e6e2bf60c1dcb01cef328e133905`; historical MSYS2 Windows recipe at commit `c32cb4bc3e7de5dfc31415748daabe79c469d5fb`. |
| x265 4.3 | Official release tarball, SHA-256 `83c53e4c8bbb8f1e33ed59e10a7d621d1d7801ca853910c3eb41f038b8ffb121`; historical MSYS2 recipe at commit `f6ae36581d8dd1f6878442575cc8471830b863ed`, including its `0001-missing-include.patch` with matching recipe hash. Upstream source headers permit GPLv2 or any later version; the short wheel summary saying only GPLv2 is not the complete grant. |
| Replacement FFmpeg 9.0.2 | Official release tarball, SHA-256 `8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e`; rebuilt using `tools/ffmpeg/Dockerfile` and `build.sh`. |
| Replacement x264 | Official VideoLAN stable revision `b35605ace3ddf7c1a5d67a2eb553f034aef41d55`, archive SHA-256 `cd71a7515b0e9a012e1ac9b1f8415bebcaf6fc97d4db32286642ac4c0fbe24f9`. Statically linked into the replacement FFmpeg under GPLv3-or-later. |

The source archives retain their own licences. They are not relicensed as
Seasonal Frames' original code. `tools/collect_dependency_notices.py` preserves
upstream licence, copyright, copying and Qt attribution files. The collected
notice set contains 518 files from these archives. Retain installed package
notices for CPython, NumPy/OpenBLAS, OpenCV, Pillow, imageio-ffmpeg and their
bundled components too. GCC runtime exception and MinGW notices are included
with the build materials; do not replace them with a generic GPL label.

## Why replace the existing encoder

The current private Windows bundle contains a large Gyan FFmpeg executable
with many statically linked libraries. Supplying just FFmpeg's source would
not cover those libraries. The replacement is a small build using FFmpeg and
x264 only, plus the compiler runtime and Windows system libraries. It supports
the raw RGB input, H.264 MP4 output and decoding used by our export checks.
Its configure settings, package versions, build logs, PE imports and hashes
were retained. Its only PE imports are Windows system libraries.

The replacement executable built successfully, SHA-256
`a20859f054aab2966ceb99efca4ed8c53995fe8588ff6582c1ff6f6c91c93b30`.
Microsoft Defender's organisational executable-reputation rule refused to
run it on the build laptop (event 1121). No security settings were changed and
no alternative execution route was used to bypass that restriction. Compilation
and static imports are not a substitute for a successful Windows export test.

## Still required for the Windows download

1. Test the replacement encoder on a permitted Windows machine, or after an
   authorised IT review; verify ordinary and two-pass size-limited MP4 export.
2. Assemble a fresh bundle using that encoder. Omit OpenCV's unused separately
   bundled `opencv_videoio_ffmpeg500_64.dll`; the editor's preview and export
   use the application's own renderer and standalone encoder. Check this on
   the actual final runtime.
3. Include the collected notices, source/archive manifest and clear source
   download directions with the binary. Keep Python modules and shared
   libraries replaceable; impose no extra EULA or debugging restrictions.
4. Compare the shipped copyleft binary versions and any distributor patches
   against the collected archives/recipes. Do not infer coverage from version
   numbers alone, or treat a wheel archive as its native library source.
5. Run the final packaged tests, update the native-file/hash inventory and
   publish the matching dependency source archive beside the Windows ZIP.

The old private binary downloads still require this treatment or removal before
the repository becomes public. The live release review found v1.1 and v1.2,
with no separate v1 release. Retiring a release's obsolete attachments does
not require deleting the Git source history or tags.

## Primary guidance and upstream sources

- [FFmpeg licence and distribution guidance](https://ffmpeg.org/legal.html)
- [Qt open-source obligations](https://www.qt.io/development/open-source-lgpl-obligations)
- [Qt 6.12.0 source metadata](https://download.qt.io/official_releases/qt/6.12/6.12.0/single/qt-everywhere-src-6.12.0.tar.xz.mirrorlist)
- [PySide 6.12.0 source metadata](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/pyside-setup-everywhere-src-6.12.0.tar.xz.mirrorlist)
- [pillow-heif release](https://pypi.org/project/pillow-heif/1.8.1/)
- [x264 upstream](https://code.videolan.org/videolan/x264)
