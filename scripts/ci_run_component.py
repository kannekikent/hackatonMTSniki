import os
from pathlib import Path
import subprocess
import sys

component = sys.argv[1]
root = Path.cwd()
runner = root / 'scripts/ci_unittest.py'
args = ['tests']
if component == 'backend':
    args += ['--exclude-pattern', 'test_postgres*.py']
if (root / component / 'uv.lock').is_file():
    command = ['uv', 'run', '--directory', component, '--frozen', 'python', str(runner), *args]
else:
    command = [sys.executable, str(runner), f'{component}/tests']
subprocess.run(command, check=True)
