# Architecture and project storage

Seasonal Frames is a Python/PySide6 desktop app. Normal image analysis and rendering are local, without a model service or network call.

| File | Responsibility |
| --- | --- |
| main.py | Main window, project lifecycle and user actions |
| widgets.py | Preview, settings, fade/marker editors and reusable controls |
| jobs.py | Background task execution and progress/cancellation |
| project.py | Data classes, date grouping, image loading and project persistence |
| project_bundle.py | Portable ZIP export/import, path validation and collision-free unpacking |
| alignment.py | Candidate matching, sequence selection and transforms |
| landmarks.py | Landmark matching and fitting from approved observations |
| edge_editor.py | Corresponding physical-edge points and review |
| warp_editor.py / warping.py | Perspective and bounded local corrections |
| video.py | Timeline, shared crop, preview rendering and FFmpeg export |
| package_portable.py | Windows runtime staging and ZIP generation |
| smoke.py / test_project_bundle.py | Generated-scene integration checks and portable-storage tests |

## Saved project

`.seasons` is UTF-8 JSON. `project.save` writes a temporary manifest and replaces the target atomically. The project folder contains a Photos subfolder; saved photo paths are relative to it. Photo keys are SHA-256 hashes of the stored file bytes. Copying an entire project folder therefore needs no original absolute path.

The manifest stores settings, photo metadata, automatic alignments, manual adjustments, scenes grouped by interval, reference photo, pair errors, fade overrides, landmark observations/hidden states and optional local warps. Version 1 projects remain readable; version 2 includes warps. The typed loader checks supported versions, paths and transform data. It is not a general-purpose arbitrary JSON schema validator.

Landmark observations are photo coordinates, with the reference photo identified explicitly. Sequential review carries approved positions forward. Perspective transforms address projective changes; local warps address bounded mismatches. Neither recovers missing scene content or physically eliminates parallax across all depths.

ZIP export snapshots a project without redirecting the open project's photo paths. Import validates archive paths, rejects links/duplicate names and unpacks into a fresh folder. It includes all imported photos, even skipped groups. Publishing a project needs a separate privacy/content review.
