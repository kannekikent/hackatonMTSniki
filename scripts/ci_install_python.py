"""Use module-owned frozen locks, failing on missing or ambiguous declarations."""
import json
from pathlib import Path
import subprocess
import sys


def run(*args):
    subprocess.run(args, check=True)


component = sys.argv[1]
root = Path(component)
if component == 'backend':
    run('uv', 'sync', '--directory', component, '--frozen', '--python', '3.11')
elif (root / 'pyproject.toml').exists() or (root / 'uv.lock').exists():
    if not all((root / file).is_file() for file in ('pyproject.toml', 'uv.lock')):
        raise SystemExit('Both pyproject.toml and uv.lock are required')
    run('uv', 'sync', '--directory', component, '--frozen', '--python', '3.11')
elif component == 'agent_core':
    run(sys.executable, '-m', 'pip', 'install', '-r', 'agent_core/spikes/requirements-a01.lock')
    run(sys.executable, '-m', 'pip', 'check')
    run(sys.executable, '-c', 'import gigachat, httpx, pydantic')
else:
    declaration = json.loads(Path('data_platform/dependencies.lock.json').read_text(encoding='utf-8'))
    if (declaration['lock_version'] != 1 or declaration['python_target'] != '3.11'
            or declaration['third_party_dependencies'] != []):
        raise SystemExit('Use module pyproject.toml + uv.lock for non-stdlib dependencies')
    print(f'{component}: explicit C01 stdlib-only dependency declaration')
