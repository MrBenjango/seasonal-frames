# SPDX-License-Identifier: GPL-3.0-only
"""Record build inputs; this is not a complete corresponding-source bundle."""
import argparse
from hashlib import sha256
import importlib.metadata as metadata
import json
from pathlib import Path
import subprocess
import sys


def inventory(dependencies):
    result = {'status': 'Binary source coverage not verified', 'distributions': [], 'native_files': []}
    for dist in metadata.distributions(path=[str(dependencies)]):
        result['distributions'].append({'name': dist.metadata['Name'], 'version': dist.version,
            'licence_files': [str(path) for path in dist.files or []
                              if 'licen' in str(path).lower() or 'copying' in str(path).lower()]})
    for path in sorted(dependencies.rglob('*')):
        if path.is_file() and path.suffix.lower() in ('.dll', '.pyd', '.exe'):
            result['native_files'].append({'path': path.relative_to(dependencies).as_posix(),
                'bytes': path.stat().st_size, 'sha256': sha256(path.read_bytes()).hexdigest()})
    for path in dependencies.glob('imageio_ffmpeg/binaries/*.exe'):
        result['ffmpeg_version'] = subprocess.check_output([str(path), '-version'], text=True, errors='replace')
        result['ffmpeg_licence'] = subprocess.check_output([str(path), '-L'], text=True, stderr=subprocess.STDOUT, errors='replace')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dependencies', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.dependencies is None:
        from PIL import Image
        args.dependencies = Path(Image.__file__).resolve().parent.parent
    args.output.write_text(json.dumps(inventory(args.dependencies), indent=2), encoding='utf-8')
    print('Wrote dependency inventory. Corresponding-source verification is still required.')
