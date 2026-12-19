import os
import subprocess
from functools import lru_cache
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parent
_VERSION_PATHS = (_APP_DIR.parent / 'VERSION', _APP_DIR.parent.parent / 'VERSION')


def _read_version() -> str:
    override = os.environ.get('KURBITS_VERSION', '').strip()
    if override:
        return override
    for path in _VERSION_PATHS:
        if path.is_file():
            value = path.read_text(encoding='utf-8').strip()
            if value:
                return value
    return 'dev'


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ['git', *args], cwd=_APP_DIR, capture_output=True, text=True, timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


@lru_cache(maxsize=1)
def version_info() -> dict:
    commit = os.environ.get('KURBITS_GIT_COMMIT') or _git('rev-parse', 'HEAD')
    ref = os.environ.get('KURBITS_GIT_REF') or _git('rev-parse', '--abbrev-ref', 'HEAD')
    return {
        'version': _read_version(),
        'commit': commit,
        'commit_short': commit[:7] if commit else None,
        'ref': ref,
        'build_date': os.environ.get('KURBITS_BUILD_DATE') or None,
    }