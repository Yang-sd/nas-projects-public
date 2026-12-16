#!/usr/bin/env python3
"""Upload and verify a new release without touching current or production data."""
import hashlib
import io
from pathlib import Path
import re
import subprocess
import sys
import tarfile

root = Path(__file__).resolve().parents[1]
if len(sys.argv) != 3 or not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]+', sys.argv[2]):
    raise SystemExit('usage: stage-nas.py nas VERSION')
patterns = ['src/ai_novel_studio/*.py', 'web-vue/dist/**/*', 'web-vue/src/*', 'web-vue/public/*',
            'web-vue/*.json', 'web-vue/*.yaml', 'web-vue/*.ts', 'web-vue/index.html', 'scripts/nas-*',
            'tests/test*.py', 'tests/desktop_smoke.py', 'tests/desktop_smoke.cjs', 'tests/desktop_controls.cjs',
            'web/assets/styles-20260905-0030.css', 'docs/MIGRATION-VUE-FASTAPI.md', 'scripts/stage-nas.py', 'requirements-fastapi.txt', 'AGENTS.md', 'README.md']
files = sorted({f for pattern in patterns for f in root.glob(pattern) if f.is_file()})
buffer = io.BytesIO()
with tarfile.open(fileobj=buffer, mode='w:gz', format=tarfile.GNU_FORMAT) as tar:
    for f in files:
        tar.add(f, arcname=f.relative_to(root))
    hashes = ''.join(f'{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(root)}\n' for f in files).encode()
    manifest = tarfile.TarInfo('SHA256SUMS')
    manifest.size = len(hashes)
    tar.addfile(manifest, io.BytesIO(hashes))
command = '''set -eu
cd ~/project/ai-novel-studio
mkdir -p releases
mkdir releases/VERSION
cd releases/VERSION
tar -xzf -
sha256sum -c SHA256SUMS >/dev/null
if [ -L ../../current ]; then
  cp -a ../../current/.venv .venv
else
  cp -a ../../.migration-vue-fastapi-20261002/.venv .venv
fi
PYTHONPATH=src .venv/bin/python -B -c 'from ai_novel_studio.fastapi_api import create_app;print("routes",len(create_app().routes))'
'''.replace('VERSION', sys.argv[2])
subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=12', '-o', 'ConnectionAttempts=3',
                sys.argv[1], command], input=buffer.getvalue(), check=True, timeout=90)
print('Verified', len(files), 'files for', sys.argv[2])
