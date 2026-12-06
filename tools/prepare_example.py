# SPDX-License-Identifier: GPL-3.0-only
"""Prepare the authorised JPEG example in a new folder, without changing pixels."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import struct
import sys

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from PIL import Image
from project import image_at, load
from video import Renderer, Timeline


def public_jpeg(path):
    """Keep the main JPEG codestream, colour profile, orientation and dates."""
    data = path.read_bytes()
    if not data.startswith(b'\xff\xd8'):
        raise ValueError('This publication helper supports JPEG photos only.')
    with Image.open(path) as image:
        original = image.getexif()
        clean = Image.Exif()
        for tag in (274, 306):
            if tag in original:
                clean[tag] = original[tag]
        section = original.get_ifd(34665)
        dates = {tag: section[tag] for tag in (36867, 36868, 36880, 36881, 36882, 37520, 37521, 37522)
                 if tag in section}
        if dates:
            clean[34665] = dates
        exif = clean.tobytes() if clean else b''
    result = bytearray(b'\xff\xd8')
    if exif:
        result.extend(b'\xff\xe1' + struct.pack('>H', len(exif) + 2) + exif)
    pos = 2
    while pos < len(data):
        start = pos
        if data[pos] != 255:
            raise ValueError('Invalid JPEG marker.')
        while data[pos] == 255:
            pos += 1
        marker = data[pos]
        pos += 1
        if marker == 0xDA:
            end = data.index(b'\xff\xd9', pos) + 2
            result.extend(data[start:end])
            return bytes(result)
        if marker == 0xD9:
            raise ValueError('JPEG has no image scan.')
        length = int.from_bytes(data[pos:pos + 2], 'big')
        if length < 2 or pos + length > len(data):
            raise ValueError('Invalid JPEG segment length.')
        payload = data[pos + 2:pos + length]
        # Preserve decoding tables, JFIF/Adobe interpretation and ICC profiles.
        app_or_comment = 0xE0 <= marker <= 0xEF or marker == 0xFE
        if (not app_or_comment or marker in (0xE0, 0xEE)
                or marker == 0xE2 and payload.startswith(b'ICC_PROFILE\0')):
            result.extend(data[start:pos + length])
        pos += length
    raise ValueError('Incomplete JPEG.')


def prepare(project_path, output, preview=None):
    project_path, output = project_path.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(project_path.parent):
        raise ValueError('Choose a new folder outside the original project.')
    original_hash = sha256(project_path.read_bytes()).hexdigest()
    project = load(project_path)
    output.mkdir(parents=True)
    photos_folder = output / 'Photos'
    photos_folder.mkdir()
    replacements, records = {}, []
    for index, (key, photo) in enumerate(project.photos.items(), 1):
        source = Path(photo.path)
        clean = public_jpeg(source)
        new_key = sha256(clean).hexdigest()
        if new_key in replacements.values():
            raise ValueError('Metadata removal produced duplicate photos; review before merging.')
        target = photos_folder / f'{new_key}.jpg'
        target.write_bytes(clean)
        # Check the complete, orientation-corrected RGB image, not a thumbnail.
        before = image_at(photo)
        with Image.open(target) as image:
            from PIL import ImageOps
            after = ImageOps.exif_transpose(image).convert('RGB')
        if before.size != after.size or before.tobytes() != after.tobytes():
            raise ValueError(f'Pixel preservation failed for photo {index}.')
        replacements[key] = new_key
        records.append({'sha256': new_key, 'path': f'Photos/{new_key}.jpg',
                        'taken': photo.taken, 'date_source': photo.date_source,
                        'width': photo.width, 'height': photo.height})
        print(f'Prepared and pixel-checked {index}/{len(project.photos)}', flush=True)

    pattern = re.compile(r'[0-9a-f]{64}')
    def replace(value):
        if isinstance(value, str):
            return pattern.sub(lambda match: replacements.get(match[0], match[0]), value)
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            return {replace(key): replace(item) for key, item in value.items()}
        return value
    manifest = replace(json.loads(project_path.read_text(encoding='utf-8')))
    for index, (old, new) in enumerate(replacements.items(), 1):
        photo = manifest['photos'][new]
        photo['path'] = f'Photos/{new}.jpg'
        photo['name'] = f'{index:03d}-{photo["taken"][:10]}.jpg'
    target_project = output / 'Seasonal Frames.seasons'
    target_project.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    public = load(target_project)
    first, second = Timeline(project), Timeline(public)
    assert first.duration == second.duration
    assert [replacements[k] for k in first.keys] == second.keys
    before, after = Renderer(project, (640, 360)), Renderer(public, (640, 360))
    import numpy as np
    times = sorted(set([0., *np.linspace(0, max(0, first.duration - .01), 13).tolist()]))
    for time in times:
        np.testing.assert_array_equal(before.frame(time), after.frame(time))
    for source, name in ((SOURCE / 'examples/sheffield-park/README.md', 'README.md'),
                         (SOURCE / 'examples/LICENSE.md', 'ASSET-LICENSE.md'),
                         (SOURCE / 'LICENSES/CC-BY-4.0.txt', 'CC-BY-4.0.txt')):
        shutil.copy2(source, output / name)
    # Standalone asset licence links must work inside the project ZIP too.
    licence = output / 'ASSET-LICENSE.md'
    licence.write_text(licence.read_text(encoding='utf-8').replace('../LICENSES/CC-BY-4.0.txt', 'CC-BY-4.0.txt'), encoding='utf-8')
    readme = output / 'README.md'
    readme.write_text(readme.read_text(encoding='utf-8').replace('../LICENSE.md', 'ASSET-LICENSE.md'), encoding='utf-8')
    if preview:
        shutil.copy2(preview, output / 'Preview.mp4')
    report = {'credit': 'Wren Martin', 'licence': 'CC-BY-4.0',
              'source': 'https://github.com/MrBenjango/seasonal-frames',
              'metadata': 'Auxiliary JPEG metadata removed; main image pixels verified identical.',
              'photos': records, 'rendered_frames_identical': len(times),
              'selected_photos': len(second.keys), 'duration_seconds': second.duration,
              'selected_year_counts': dict(Counter(public.photos[k].date.year for k in second.keys))}
    (output / 'PHOTO-MANIFEST.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    if sha256(project_path.read_bytes()).hexdigest() != original_hash:
        raise ValueError('The original project changed during preparation.')
    print(json.dumps({key: value for key, value in report.items() if key != 'photos'}, indent=2))
    return target_project


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--preview', type=Path)
    args = parser.parse_args()
    prepare(args.project, args.output, args.preview)
