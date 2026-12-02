"""Capture before printing, redact generated credentials; never dump env/config."""
import os
import subprocess
import sys

result = subprocess.run(sys.argv[1:], capture_output=True, text=True, errors='replace')
output = result.stdout + result.stderr
for key, value in os.environ.items():
    if value and ('PASSWORD' in key or 'TOKEN' in key or 'CREDENTIAL' in key):
        output = output.replace(value, '[REDACTED]')
print(output)
raise SystemExit(result.returncode)
