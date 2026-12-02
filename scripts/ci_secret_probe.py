"""Synthetic credential rejection/redaction, isolated from project history."""
from pathlib import Path
import subprocess
import json
import sys
import tempfile

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    token = 'ghp_' + 'aB9cD8eF7gH6iJ5kL4mN3pQ2rS1tU0vW9xY8'
    (root / '.env').write_text('GITHUB_TOKEN=' + token + '\n')
    report = root / 'redacted.json'
    result = subprocess.run([sys.argv[1], 'dir', folder, '--config', sys.argv[2],
                             '--redact=100', '--no-banner', '--log-level=error',
                             '--ignore-gitleaks-allow', '--report-format', 'json',
                             '--report-path', str(report)], capture_output=True, text=True, timeout=30)
    if result.returncode != 1 or token in result.stdout + result.stderr:
        raise SystemExit('Secret rejection/redaction probe failed')
    findings = json.loads(report.read_text(encoding='utf-8'))
    if token in report.read_text(encoding='utf-8') or not any(
        finding.get('RuleID') == 'github-pat' and finding.get('File', '').endswith('.env')
        for finding in findings
    ):
        raise SystemExit('Secret probe did not identify expected rule/file with redaction')
    print('Negative probe synthetic-secret: exit=1, github-pat/.env finding and redaction verified')
