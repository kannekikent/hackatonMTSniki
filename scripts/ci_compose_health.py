"""Platform smoke; never claims agent execution. No secret-bearing dumps."""
import argparse
import json
from pathlib import Path
import subprocess
from urllib.request import urlopen


def command(*args):
    return subprocess.check_output(args, text=True)


def health(api, frontend):
    for address in (api + '/health', frontend + '/health'):
        with urlopen(address, timeout=10) as response:
            if response.status != 200 or json.load(response) != {'status': 'ok'}:
                raise RuntimeError('Invalid health response')
    with urlopen(frontend + '/', timeout=10) as response:
        if response.status != 200 or b'<div id="root">' not in response.read():
            raise RuntimeError('Frontend root missing')


def compose_checks(api):
    compose = ['docker', 'compose', '-f', 'infrastructure/compose.yml']
    config = json.loads(command(*compose, 'config', '--format', 'json'))
    if config['services']['db'].get('ports'):
        raise RuntimeError('PostgreSQL port must not be published in platform smoke')
    b02 = Path('backend/migrate.py').is_file()
    for name in ['db', 'backend', 'frontend'] + (['migrate'] if b02 else []):
        cid = command(*compose, 'ps', '--all', '--quiet', name).strip()
        if not cid:
            raise RuntimeError(f'Missing container: {name}')
        container = json.loads(command('docker', 'inspect', cid))[0]
        state = container['State']
        if name == 'migrate':
            if state['Status'] != 'exited' or state['ExitCode'] != 0:
                raise RuntimeError('Migrator did not complete successfully')
        elif state.get('Health', {}).get('Status') != 'healthy':
            raise RuntimeError(f'Unhealthy service: {name}')
        if b02 and name == 'backend':
            env = dict(item.split('=', 1) for item in container['Config']['Env'])
            mounts = {item['Destination'] for item in container['Mounts']}
            if ('/run/secrets/postgres_password' in mounts
                    or env.get('POSTGRES_USER') != 'mts_app'
                    or env.get('POSTGRES_PASSWORD_FILE') != '/run/secrets/app_password'):
                raise RuntimeError('Administrative credentials exposed to backend')
    if b02:
        with urlopen(api + '/api/v1/projects', timeout=10) as response:
            actual = sorted(item['project_id'] for item in json.load(response)['items'])
        expected = sorted(p.parent.name for p in Path('data_platform/projects').glob('*/project.json')
                          if json.loads(p.read_text(encoding='utf-8'))['status'] == 'ready')
        if actual != expected:
            raise RuntimeError('Runnable catalog differs from trusted ready manifests')
        probe = ('from database import DatabaseSettings; from contracts.types import RunContext; '
                 'from pathlib import Path; '
                 'assert not Path("/run/secrets/postgres_password").exists(); '
                 'db=DatabaseSettings.from_env().connect(); '
                 'assert db.execute("SELECT current_user").fetchone()[0] == "mts_app"; '
                 'assert db.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0] is False; '
                 'db.close(); print("Unprivileged application connection and contracts: PASS")')
        subprocess.run([*compose, 'exec', '-T', 'backend', '/app/backend/.venv/bin/python', '-c', probe], check=True)
        print(f'B02 migrator, app role, secret separation, runnable catalog ({len(expected)}): PASS')
    subprocess.run([*compose, 'exec', '-T', 'db', 'psql', '-v', 'ON_ERROR_STOP=1', '-U', 'mts_platform', '-d', 'mts_platform', '-c', 'SELECT 1;'], check=True)
    print('Platform smoke PASS; no agent end-to-end was run')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--api', default='http://127.0.0.1:8000')
    p.add_argument('--frontend', default='http://127.0.0.1:5173')
    p.add_argument('--http-only', action='store_true')
    args = p.parse_args()
    health(args.api, args.frontend)
    if not args.http_only:
        compose_checks(args.api)
