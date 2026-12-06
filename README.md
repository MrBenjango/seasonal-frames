# Seasonal Frames

Turn repeated photographs of the same place into an aligned seasonal video. Seasonal Frames is a local Windows desktop app: import photos, group them by date, preview the result, adjust difficult matches and export an MP4.

Concept and iterative testing: **Benji (@MrBenjango)**. Example photography: **Wren Martin**. The initial implementation was generated with **OpenAI Codex/ChatGPT**, guided by Benji's requirements and feedback. See [AUTHORS.md](AUTHORS.md).

## Start here

- **Run the app:** this is currently a **source-and-example release**. Install 64-bit Python 3.12 and follow [Run from source](#run-from-source) below. A ready-to-run Windows ZIP is not currently offered publicly; its dependency packaging and Windows validation remain in progress.
- **Editable example:** download the Sheffield Park example ZIP from the same release. In the app, choose **Open project**, select the ZIP and choose an unpack location. Or extract it yourself and open **Seasonal Frames.seasons** inside. Keep **Photos** beside it.
- **Reference video:** the example includes **Preview.mp4**, also supplied separately with the release. The saved example includes manual corrections; it is not a promise of automatic alignment alone.

The source, example photos, saved project and reference video are available in [Releases](https://github.com/MrBenjango/seasonal-frames/releases/latest). The example is usable from the source-running app. The optional **Seasonal.Frames.Licensing.Materials.zip** contains collected upstream sources, build recipes and notices for the Windows packaging work; it is not an application installer or a statement that a binary has passed validation. See the [licensing audit](docs/licensing-audit.md).

Windows 10/11, 64-bit, is the supported build target. Source execution and packaging have been tested on Windows with Python 3.12. Other operating systems have not been validated. Photo processing and video export run entirely on your computer, without an AI service, login or internet connection. Installing dependencies and building a package can require internet access.

## Features

- Group by day, week, month, year or visit, using capture metadata and falling back to file modification time.
- Compare candidates across the series, select a sequence and align to a common frame with OpenCV; retry poor matches with a more detailed search.
- Preview first, with separate holds/fades, per-transition timing, optional fade to/from black, loops and consistent date labels.
- Refine with onion-skin comparison, a cursor magnifier, landmarks, perspective/local warps and physical-edge matching.
- Save editable projects with their photos; export MP4 at normal quality or under a chosen limit, such as **19.9 MB**.

## A normal session

1. Drop photos or a folder into the app. Filenames do not determine their order. Check dates, especially for messaging-app copies.
2. Choose grouping, hold time, fade time, date label and ending in **Video settings**. Generate the preview.
3. Watch or scrub the timeline. Pause on a jump and open **Edit this fade**. Swap the shot, change that fade's duration or turn off **Include in video** to skip the group.
4. Use the alignment controls below as needed. Later timing changes preserve selections, skipped groups and saved adjustments.
5. Save the project and choose **Export MP4**. Project saving and video export are separate actions.

### Alignment controls

**Alignment markers** matches the same physical landmarks in two photos. Menus contain the shots selected for the video. Place points on the reference, then use **Find matches** or place their matches manually. The magnifier shows the original photo; arrow keys move a selected marker by one source pixel. Use **Not visible in this photo** when a point is hidden. To move an existing marker on the reference, select it and enable **Place selected on reference**.

**Apply alignment** updates the photo under review. **Apply and next** makes that approved photo the new reference and advances to the next selected photo, carrying approved marker positions forward. Choose a non-neighbouring reference if a feature is clearer there. **Use markers** returns to the fade editor; **Apply changes** saves the edit.

**Perspective and local warp** adjusts corners or small regions. Move a local pin to correct a feature; leave another pin unmoved to anchor nearby geometry. Check the blend and **Show before**, then choose **Use warp** and **Apply changes**.

The current source supports up to **12 local pins** per photo. Older builds limited to eight pins cannot open a project that uses more than eight; use the accompanying updated build for such projects.

**Align an edge** matches points on a physical edge, such as a boardwalk or wall. Pick at least two corresponding points spread along the edge. A joint or bolt is more dependable than an unmarked line. **Preview alignment**, inspect it, then **Use alignment** and **Apply changes**. Check both sides after local corrections.

### Portable projects and size limits

**Share project → Export project ZIP** includes the `.seasons` file, every imported photo and all edits. Open the ZIP on another computer. Saved paths are relative: the original username, drive and photo locations are unnecessary. **Save a copy to a folder** creates an editable checkpoint. Opening a ZIP again creates a new folder rather than replacing the previous copy.

Sharing does **not** anonymise photos. Review metadata and visible contents before publishing. This repository's example is prepared separately; see its [datasheet](examples/sheffield-park/README.md).

**Export MP4 → Limit file size** adjusts encoding and verifies the completed file before saving. **High quality** uses the standard settings.

## Run from source

Install 64-bit Python 3.12. In PowerShell, from this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Requirements pin the versions used for the current build. For multiple laptops, clone the repository on each; commit and push code changes on one, then pull before editing on the other. Keep virtual environments, photos and exports out of Git history. Large examples belong in release downloads.

## Validate and build

Run these in order:

```powershell
.\.venv\Scripts\python.exe -m compileall -q alignment.py edge_editor.py jobs.py landmarks.py main.py package_portable.py project.py project_bundle.py video.py warp_editor.py warping.py widgets.py tools
.\.venv\Scripts\python.exe test_project_bundle.py
.\.venv\Scripts\python.exe test_warp_limits.py
.\.venv\Scripts\python.exe smoke.py --full
.\.venv\Scripts\python.exe package_portable.py
```

Bundle tests cover relocation, edit preservation, ZIP path checks, cancellation and Windows lock recovery. The full smoke test uses 120 generated photos and exercises selection, alignment, editors, legacy projects and MP4 export. There is no separate formatter, linter or type-check command configured.

The packager downloads the official embedded CPython runtime and verifies its pinned checksum. Output: **dist/Seasonal Frames.zip**. See [BUILDING.md](BUILDING.md) for layout and public distribution requirements. Packaging alone does not satisfy third-party source obligations.

## Limits and contributions

Foliage, snow, shadows, major viewpoint changes and depth/parallax can defeat matching. One perspective transform cannot align all depth planes. Strong local corrections can bend straight edges. Match physical features rather than shadows, use restrained corrections and shorten fades when moving leaves ghost.

The example is an edited regression reference, not labelled ground truth. Importing does not train a model. Live/Motion Photo video extraction is not implemented.

Report the affected date pair, steps, app build and expected result in [Issues](https://github.com/MrBenjango/seasonal-frames/issues), sharing only permitted materials. See [CONTRIBUTING.md](CONTRIBUTING.md) and [architecture](docs/architecture.md).

## Licences

Original application code is **GNU GPL version 3**; see [LICENSE](LICENSE) and [COPYRIGHT.md](COPYRIGHT.md). Use, modification and commercial redistribution are permitted under those terms. Libraries retain their own rights and terms; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The designated example photos, `.seasons` project and reference video are separately **CC BY 4.0**, credited to **Wren Martin**. See [examples/LICENSE.md](examples/LICENSE.md). This does not license other users' photographs. Suggested credit: “Sheffield Park seasonal example by Wren Martin, CC BY 4.0; edited with Seasonal Frames.”
