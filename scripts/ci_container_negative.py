"""Deliberately broken fixtures in temporary paths; never edit component source."""
from pathlib import Path
import subprocess
import sys
import tempfile


def reject(label, reason, command):
    subprocess.run([sys.executable, 'scripts/ci_expect_failure.py', label,
                    '--exit-code', '1', '--contains', reason, '--', *command], check=True)


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    (root / 'Dockerfile').write_text('FROM scratch\nRUN /nonexistent-command\n')
    reject('docker-build', 'nonexistent-command', ['docker', 'build', '--no-cache', str(root)])
    base = ['docker', 'compose', '-f', 'infrastructure/compose.yml']
    if Path('backend/migrate.py').exists():
        reject('migration-missing-secret', 'Migration failed (RuntimeError)', [*base, 'run', '--rm', '--no-deps', '-e',
               'APP_PASSWORD_FILE=/nonexistent-ci-fixture', 'migrate'])
    override = root / 'unhealthy.json'
    override.write_text('{"services":{"backend":{"healthcheck":{"test":["CMD","python","-c","raise SystemExit(1)"],"interval":"1s","timeout":"1s","retries":1,"start_period":"0s"}}}}')
    reject('unhealthy-backend', 'unhealthy', [*base, '-f', str(override), 'up', '-d', '--wait', '--wait-timeout', '20', 'backend'])
