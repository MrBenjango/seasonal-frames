# Building and distributing Seasonal Frames

## Current public release

The public release supplies source and the licensed example, without Windows
application binaries. Install the dependencies from their upstream distributors
to run from source. The developer packager below produces a local development
bundle; its output is not automatically approved for public redistribution.
Collected upstream sources, notices and the replacement encoder build scripts
are described in [the licensing audit](docs/licensing-audit.md).

## Development build

Use 64-bit Python 3.12 and the pinned requirements in README.md. The commands below run after dependency installation:

```powershell
.\.venv\Scripts\python.exe test_project_bundle.py
.\.venv\Scripts\python.exe smoke.py --full
.\.venv\Scripts\python.exe package_portable.py
```

The packager uses the official CPython 3.12.10 embedded x64 archive from python.org, checked against the SHA-256 in package_portable.py. Override download/cache locations with `--runtime`, `--dependencies`, `--build-dir` and `--output`; `--stage-only` leaves an unpacked development bundle.

The portable layout uses CPython's GUI executable as Seasonal Frames.exe. Python source lives in `_app`, dynamically loaded packages in `_libraries`, and the embedded standard library in python312.zip. Python's original licence remains LICENSE.txt. Seasonal Frames' GPL is COPYING.GPL-3.0.txt. Project notices, documentation and build inputs are in `Source-and-notices`. No signing or official OpenAI publisher identity is implied by reusing the signed CPython executable.

## Modifying the bundle

The app source is supplied as readable `.py` files and in the source archive. Edit a source checkout and rerun the validation and packager. Keep `_libraries` replaceable and retain its `.dist-info` notices. Do not prohibit debugging, replacement or reverse engineering required by dependency licences. The project does not impose an extra EULA.

## Public binary release gate

The installed wheels include copyleft native components, notably Qt/PySide6/Shiboken, HEIF/HEVC libraries and a GPL-enabled FFmpeg executable. A wheel, upstream homepage or our application source ZIP is **not** the complete corresponding source for all of those binaries.

Before public redistribution, collect and verify the exact corresponding dependency sources, relevant patches, build/configuration scripts and required notices, including statically linked FFmpeg components. Supply them alongside the binary or through a licence-compliant source arrangement with clear, maintained download directions. Record hashes and versions. Do not promise to supply sources that have not actually been obtained.

Current status: application source and original-code licensing are prepared; exact third-party binary source coverage is not yet verified. The generated Windows bundle is a development/private test artifact until this gate is cleared. See THIRD_PARTY_NOTICES.md and RELEASE_CHECKLIST.md. Do not mark the public release complete merely because the app runs.

The pinned replacement FFmpeg build in `tools/ffmpeg` compiled successfully,
but an organisational Windows Defender rule blocked execution on the build
laptop. Its normal and file-size-limited Windows export tests remain pending.
Do not weaken security settings or use a different execution route to bypass
that restriction; complete validation on a permitted machine or after an
authorised IT review. Existing private binaries are not substitutes for the
pending sourced/notice-complete package.

## Example preparation

The helper below is specific to JPEG photo projects. It writes a new folder, preserves image pixels and updates every photo-hash reference after removing auxiliary metadata. It does not detect faces or grant permission to publish other people's photographs.

```powershell
.\.venv\Scripts\python.exe tools/prepare_example.py --project "C:\path\Seasonal Frames.seasons" --output "C:\path\Public example" --preview "C:\path\Preview.mp4"
```

The destination must not already exist. The tool checks decoded pixels and project rendering before success, and leaves the original project untouched. The output includes the designated example's CC BY licence credited to Wren Martin; use it only for this authorised example, or adapt the asset licence for your own materials before sharing. Review its contents before publication.
