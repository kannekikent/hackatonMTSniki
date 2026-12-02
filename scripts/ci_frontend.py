"""Recursive Node discovery with explicit nonempty/no-skip policy."""
from pathlib import Path
import re
import subprocess

files = sorted(str(p) for p in Path('frontend/tests').rglob('*')
               if p.is_file() and any(p.name.endswith(s) for s in ('.test.mjs', '.test.js', '.test.ts')))
if not files:
    raise SystemExit('No frontend test files')
result = subprocess.run(['node', '--test', '--test-reporter=tap', *files], capture_output=True, text=True)
print(result.stdout)
print(result.stderr)
if result.returncode:
    raise SystemExit(result.returncode)
counts = {name: int(value) for name, value in re.findall(r'^# (tests|skipped|todo) (\d+)\s*$', result.stdout, re.M)}
if counts.get('tests', 0) < 1 or counts.get('skipped', 0) or counts.get('todo', 0):
    raise SystemExit('Frontend empty/skipped/todo suite rejected')
