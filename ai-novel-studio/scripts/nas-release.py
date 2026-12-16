#!/usr/bin/env python3
"""Switch the single NAS writer between prebuilt releases, with automatic fallback."""
from pathlib import Path
import fcntl
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CURRENT = ROOT / 'current'
LEGACY = ROOT / '.migration-vue-fastapi-20261002'


def switch(link, target):
    temporary = link.with_name(f'.{link.name}-{os.getpid()}')
    temporary.symlink_to(target.relative_to(ROOT))
    os.replace(temporary, link)


def manage(command):
    subprocess.run([str(ROOT / 'scripts' / f'nas-{command}.sh')], cwd=ROOT, check=True)


def activate(target):
    target = target.resolve(strict=True)
    if target != LEGACY and target.parent != ROOT / 'releases':
        raise ValueError('Expected a version in releases/')
    old = CURRENT.resolve(strict=True) if CURRENT.is_symlink() else LEGACY
    if old == target:
        manage('status')
        return
    for name in ['.venv/bin/python', 'src/ai_novel_studio/fastapi_main.py', 'web-vue/dist/index.html']:
        if not (target / name).is_file():
            raise FileNotFoundError(name)
    manage('status')
    switch(ROOT / 'previous', old)
    manage('stop')
    try:
        switch(CURRENT, target)
        manage('start')
        manage('status')
    except BaseException:
        if CURRENT.resolve() == target:
            manage('stop')
        switch(CURRENT, old)
        manage('start')
        manage('status')
        raise


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: nas-release.py releases/VERSION | previous')
    with (ROOT / 'run/release.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        activate(ROOT / sys.argv[1])
