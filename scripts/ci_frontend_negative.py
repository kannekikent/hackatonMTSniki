from pathlib import Path
import shutil
import subprocess
import tempfile

source = Path('frontend').resolve()
with tempfile.TemporaryDirectory() as folder:
    target = Path(folder) / 'frontend'
    shutil.copytree(source, target, ignore=shutil.ignore_patterns('node_modules', 'dist'))
    (target / 'node_modules').symlink_to(source / 'node_modules', target_is_directory=True)
    with (target / 'src/main.tsx').open('a', encoding='utf-8') as file:
        file.write('\nconst coord03_invalid = ;\n')
    result = subprocess.run(['npm', '--prefix', str(target), 'run', 'build'], capture_output=True, text=True)
    if result.returncode == 0:
        raise SystemExit('Broken frontend unexpectedly built')
    print(f'Negative probe frontend-build: rejected exit={result.returncode} (expected)')
