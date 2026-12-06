# Public release checklist

Publication scope: **source and example only**. There is no public Windows
download until the separate binary gate below is complete. See
[the licensing audit](docs/licensing-audit.md) for the collected archives,
replacement build and current organisational Windows test restriction.

## Prepared locally

- [x] Code licence: GPL-3.0-only; original legal text included.
- [x] Designated example assets: CC BY 4.0, credited to Wren Martin as requested; legal text and attribution included.
- [x] Authorship accurately credits Benji's concept/testing, Wren Martin's example assets and Codex/ChatGPT-generated implementation.
- [x] User, developer, build, contribution, security and example documentation.
- [x] Example preparation tool preserves decoded pixels and updates portable project references.

## Verify the actual release artifacts

- [x] Run compilation, seven bundle tests and the full 120-photo synthetic smoke test against the release source.
- [x] Prepare the final example; verify all 147 photo pixels/hashes, 13 prepared-project frames and six relocated-project frames.
- [x] Check the explicit source set includes source, licences, build scripts, tests and documentation; scan for private user paths and common credential patterns. This is not a comprehensive security audit.
- [x] Confirm example includes 12 selected 2026 months only; 2025 groups are skipped.
- [ ] Review visible image contents for publication; metadata removal does not anonymise people.
- [x] Replace MP4 metadata with public attribution; verify the video stream is unchanged and the 48-second reference is under 19.9 MB.
- [x] Generate release asset hashes and local release-preparation notes.

## Public Windows redistribution: still open

- [ ] Obtain and verify exact corresponding sources, patches, build inputs/scripts and required notices for all redistributed copyleft binaries. Include statically linked FFmpeg components and the HEIF/HEVC and Qt dependencies.
- [ ] Supply those materials through a licence-compliant, maintained download arrangement and describe it beside the binary.
- [ ] Check GPL/LGPL notices, replaceability and absence of conflicting restrictions in the final Windows archive.
- [ ] Test the final packaged runtime and UI after repackaging.

Until these are complete, publish neither the new Windows binary nor the old private binary assets as an approved public release.

## GitHub publication

- [x] Put actual source and documentation on the default branch; the repository is no longer README-only. Tag the final source-release documentation revision during publication.
- [ ] Upload the licensed source archive, public example ZIP, matching standalone `.seasons` and reference MP4 to a release; put large photos in release assets, not ordinary Git history.
- [ ] Audit all existing private release assets before changing visibility. Making the repository public would expose older assets too; replacing only the newest ZIP is insufficient.
- [ ] Get final confirmation for the concrete public contents and repository visibility change.
- [ ] Verify source, licence detection, README links, release assets and hashes from the published result. Distinguish uploaded drafts from live public downloads.

GitHub repository: https://github.com/MrBenjango/seasonal-frames . Existing release tag: v1.1. Do not infer an artifact's provenance from that old label.
