"""Synthetic credential rejection/redaction, isolated from project history."""
from pathlib import Path
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    token = 'ghp_' + 'aB9cD8eF7gH6iJ5kL4mN3pQ2rS1tU0vW9xY8'
    (root / '.env').write_text('GITHUB_TOKEN=' + token + '\n')
    result = subprocess.run([sys.argv[1], 'dir', folder, '--config', sys.argv[2],
                             '--redact=100', '--no-banner', '--log-level=error',
                             '--ignore-gitleaks-allow'], capture_output=True, text=True)
    if result.returncode != 1 or token in result.stdout + result.stderr:
        raise SystemExit('Secret rejection/redaction probe failed')
    print('Negative probe synthetic-secret: rejected and redacted (expected)')
