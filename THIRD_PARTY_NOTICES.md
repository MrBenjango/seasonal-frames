# Third-party software notices and source availability

This inventory describes the current Windows development bundle. The application licence does not replace these components' terms. Retain the upstream copyright notices and licence files delivered in the packages. Versions below are from the installed build inputs; they are not a claim of a reproducible upstream build.

| Component | Build version | Upstream and licence summary |
| --- | --- | --- |
| CPython | 3.12.10 embedded x64 | https://www.python.org/downloads/release/python-31210/ ; PSF licence and bundled notices in runtime LICENSE.txt |
| PySide6 Essentials / Shiboken6 | 6.12.0 | https://code.qt.io/cgit/pyside/pyside-setup.git/ ; open-source LGPLv3/GPL options, plus module-specific Qt/third-party terms |
| NumPy | 2.5.4 | https://github.com/numpy/numpy ; BSD-style main licence and bundled numerical/SIMD component notices |
| OpenCV Python headless | 5.0.0.93 | https://github.com/opencv/opencv-python and https://github.com/opencv/opencv ; Apache-2.0 OpenCV plus package and third-party notices |
| Pillow | 13.0.0 | https://github.com/python-pillow/Pillow ; Pillow and bundled component notices |
| pillow-heif | 1.8.1 | https://github.com/bigcat88/pillow_heif ; wrapper BSD-3-Clause; binary wheels include additional copyleft libraries |
| imageio-ffmpeg wrapper | 0.8.1 | https://github.com/imageio/imageio-ffmpeg ; BSD-2-Clause; the executable has its separate licence below |
| FFmpeg executable | 9.0.2 essentials, gyan.dev | https://www.gyan.dev/ffmpeg/builds/ and https://ffmpeg.org/ ; this executable reports GPLv3-or-later (`--enable-gpl --enable-version3`) |

The pillow-heif wheel's LICENSES_bundled.txt identifies **libheif 1.23.6** and **libde265 1.1.3** (LGPLv3), **x265 4.3** (GPLv2-or-later in its upstream source header), and MinGW runtimes (GCC exception and other terms). Preserve that notice; the wrapper's BSD licence alone does not describe the wheel. Official source locations are listed in that bundled file. FFmpeg also statically links many optional components; its reported version/configuration alone is not a complete component-source manifest.

The currently installed PySide6/Shiboken distributions include commercial-licence reference text. That is not a purchased commercial licence and is not the licensing basis asserted for this project. Open-source use requires the applicable GPL/LGPL and component terms and corresponding-source obligations to be satisfied. The GPLv3 and LGPLv3 texts are included separately in this repository.

## Where notices and sources are

The packaged `_libraries` retains the installed distributions' licence files, including OpenCV LICENSE-3RD-PARTY.txt, NumPy's nested licence collection, Pillow's licence, pillow-heif's LICENSES_bundled.txt and imageio-ffmpeg's wrapper licence. `tools/inventory_dependencies.py` produces a hash inventory and records FFmpeg's own version/licence output. The current development build's inventory is in `docs/windows-dependency-inventory.json`; it is evidence of build inputs, not a corresponding-source bundle.

**Outstanding before public Windows distribution:** verify and provide complete corresponding sources and build materials for the exact copyleft binaries, including their linked dependencies, and resolve any missing upstream notices. The source references above are an investigation map, not a claim that this obligation is already fulfilled. Public source-only distribution does not bundle those native binaries; recipients install their dependencies from their respective distributors.

Primary guidance: https://ffmpeg.org/legal.html ; https://www.qt.io/development/open-source-lgpl-obligations ; https://www.gnu.org/licenses/gpl-3.0.html .

## Follow-up audit

Matching Qt/PySide and HEIF source archives, distributor build recipes and
notices have now been collected. A minimal replacement FFmpeg was built from
pinned sources, but Windows Defender policy blocked its execution on the build
laptop. It has not replaced the existing private download. See
[the detailed audit](docs/licensing-audit.md) for hashes, completed work and the
remaining Windows validation and package-assembly steps. The public binary
release gate remains open.
