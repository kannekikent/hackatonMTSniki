from pathlib import Path
import shutil
import subprocess
import tempfile

source = Path('frontend').resolve()
with tempfile.TemporaryDirectory() as folder:
    target = Path(folder) / 'frontend'
    shutil.copytree(source, target, ignore=shutil.ignore_patterns('node_modules', 'dist'))
    (target / 'node_modules').symlink_to(source / 'node_modules', target_is_directory=True)
    control = subprocess.run(['npm', '--prefix', str(target), 'run', 'build'], capture_output=True, text=True, timeout=120)
    if control.returncode:
        raise SystemExit('Negative frontend fixture clean-copy control failed')
    with (target / 'src/main.tsx').open('a', encoding='utf-8') as file:
        file.write('\nconst coord03_invalid = ;\n')
    result = subprocess.run(['npm', '--prefix', str(target), 'run', 'build'], capture_output=True, text=True, timeout=120)
    if result.returncode != 2 or 'TS1109' not in result.stdout + result.stderr:
        raise SystemExit('Broken frontend failed for an unexpected exit/reason')
    print('Negative probe frontend-build: clean control PASS, exit=2 and TS1109 verified')
