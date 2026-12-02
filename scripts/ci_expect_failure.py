"""Fixtures use expected nonzero status; success of the broken operation is an error."""
import subprocess
import sys

label, marker, *command = sys.argv[1:]
assert marker == '--' and command
result = subprocess.run(command, capture_output=True, text=True, errors='replace')
if result.returncode == 0:
    raise SystemExit(f'NEGATIVE PROBE FAILED: {label}: unexpected success')
print(f'Negative probe {label}: rejected with exit={result.returncode} (expected)')
