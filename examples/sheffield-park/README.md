# Sheffield Park editable reference

Example photography, project and reference video: **Wren Martin**. Licence: **CC BY 4.0**; see ../LICENSE.md. Concept and iterative review: **Benji (@MrBenjango)**. The saved result combines automatic alignment and guided manual corrections. The app implementation was generated with OpenAI Codex/ChatGPT.

## Contents and opening

```text
Seasonal Frames.seasons
Photos/                    147 imported JPEGs
Preview.mp4                48-second reference loop
README.md
ASSET-LICENSE.md
CC-BY-4.0.txt
PHOTO-MANIFEST.json         file hashes, dates and metadata preparation
```

Open the release's example ZIP in Seasonal Frames and choose an unpack location. Alternatively, extract the whole ZIP and open Seasonal Frames.seasons. Keep Photos beside it when moving the folder to another drive or account. All saved paths are relative.

Use the updated build/source with support for **12 local pins**. This example retains path corrections and adds separate branch anchors, so older builds limited to eight pins cannot open it.

The separate downloadable `.seasons` file requires its matching Photos folder; it does not replace the complete example ZIP.

## What it represents

- 147 photos: the original 131 plus 16 December additions.
- 14 monthly library groups, including November/December 2025. Those 2025 groups remain **skipped**. The video uses **12 selected photographs, January–December 2026 only**.
- Monthly grouping, four-second fades, zero holds, December-to-January loop: **48 seconds**. The reference MP4 is below 19.9 decimal MB.
- Seasonal foliage, shadows, snow, camera movement and depth differences from a repeated viewpoint.
- Most photos have capture metadata. The December messaging-app copies lacked it; the saved project's fallback dates are retained. They are not independently verified capture timestamps.
- Manual marker, edge and warp corrections are saved. Importing the photos afresh will not reproduce every correction automatically.

Public copies retain decoded image pixels, orientation, available capture-date fields and colour profiles. Auxiliary JPEG metadata, including unique identifiers, XMP, device details and thumbnails, is removed. Photo identifiers and dependent project references are updated. Originals are unchanged. PHOTO-MANIFEST.json lists public SHA-256 hashes, saved dates and date sources.

This is a reference/regression dataset, not annotated ground truth or a measured accuracy benchmark. Importing it does not train a model. Incidental people or scene details may remain visible; separate personality or location permissions are not asserted.

## Review a change

Watch both physical boardwalk edges, joints, the large tree and the right-hand tall evergreen. Check the incoming and outgoing fade after altering a photo. A shadow edge must not be matched to a physical edge. Moving foliage and changing snow may remain visible when solid landmarks align.

Experiment on a copy and keep Preview.mp4 as reference. To test automatic alignment alone, start a separate project from Photos and report that separately from reviewing this manually refined saved project.
