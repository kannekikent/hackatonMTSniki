"""Recursive Node discovery with explicit nonempty/no-skip policy."""
from pathlib import Path
import re
import subprocess

def validate_tap(output):
    fields = ('tests', 'pass', 'fail', 'cancelled', 'skipped', 'todo')
    counts = {}
    for field in fields:
        values = re.findall(r'^# ' + field + r' (\d+)\s*$', output, re.M)
        if len(values) != 1:
            raise ValueError(f'TAP requires exactly one {field} summary')
        counts[field] = int(values[0])
    if (len(re.findall(r'^TAP version 13\s*$', output, re.M)) != 1
            or re.search(r'^\s*(not ok\b|Bail out!)', output, re.M)
            or counts['tests'] < 1 or counts['pass'] != counts['tests']
            or any(counts[field] for field in ('fail', 'cancelled', 'skipped', 'todo'))):
        raise ValueError('TAP nonempty all-pass summary required')
    return counts


def main():
    files = sorted(str(p) for p in Path('frontend/tests').rglob('*')
                   if p.is_file() and any(p.name.endswith(s) for s in ('.test.mjs', '.test.js', '.test.ts')))
    if not files:
        raise SystemExit('No frontend test files')
    result = subprocess.run(['node', '--test', '--test-reporter=tap', *files], capture_output=True, text=True, timeout=120)
    print(result.stdout)
    print(result.stderr)
    if result.returncode:
        raise SystemExit(result.returncode)
    validate_tap(result.stdout)


if __name__ == '__main__':
    main()
