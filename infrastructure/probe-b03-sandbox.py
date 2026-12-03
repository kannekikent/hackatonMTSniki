"""Run harmless isolation probes against the pinned local Docker image."""
import os
from pathlib import Path
import tempfile
import time
from unittest.mock import patch

from sandbox import DockerSandbox, ExecutionLimit


ISOLATION = """
import os
from pathlib import Path
import socket
import sys

assert os.geteuid() == 65532
assert not Path('/var/run/docker.sock').exists()
assert not Path('/app/backend').exists()
assert not Path(sys.argv[1]).exists()
assert 'B03_LOCAL_CANARY' not in os.environ
assert not Path('/candidate/../private/canary').exists()
try:
    Path('/candidate/README.md').write_text('forbidden')
except PermissionError:
    pass
except OSError as error:
    assert error.errno == 30
else:
    raise AssertionError('candidate root is writable')
with socket.socket() as connection:
    connection.settimeout(1)
    try:
        connection.connect(('192.0.2.1', 80))
    except OSError:
        pass
    else:
        raise AssertionError('network reachable')
status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
assert int(status['CapEff'], 16) == 0
assert status['NoNewPrivs'].strip() == '1'
cg = Path('/sys/fs/cgroup')
assert (cg / 'memory.max').read_text().strip() == '536870912'
assert (cg / 'pids.max').read_text().strip() == '64'
quota, period = map(int, (cg / 'cpu.max').read_text().split())
assert quota == period
with open('/tmp/resource-test', 'wb') as output:
    try:
        output.write(b'x' * (3 * 1024 * 1024))
    except OSError as error:
        assert error.errno == 27
    else:
        raise AssertionError('file size limit was not enforced')
print('uid, network, read-only candidate, canary, socket, caps, CPU, memory, pids and file size: PASS')
"""


def python(code, *args):
    return ("python", "-I", "-B", "-c", code, *args)


def expect_limit(sandbox, candidate, code, error, **kwargs):
    try:
        sandbox.execute(candidate, python(code), **kwargs)
    except ExecutionLimit as exc:
        assert str(exc) == error, exc
    else:
        raise AssertionError(f"expected {error}")
    print(error + ": PASS", flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="b03-probe-") as directory:
        root = Path(directory).resolve()
        candidate = root / "candidate"
        candidate.mkdir()
        (candidate / "README.md").write_text("protected")
        private = root / "private"
        private.mkdir(mode=0o700)
        canary = private / "canary"
        canary.write_text("synthetic-local-canary")
        with patch.dict(os.environ, {"B03_LOCAL_CANARY": "only-on-host"}):
            sandbox = DockerSandbox(root)
            isolated = sandbox.execute(candidate, python(ISOLATION, str(canary)))
        assert isolated.exit_code == 0, isolated.output
        print(isolated.output.strip(), flush=True)
        expect_limit(sandbox, candidate, "import time; time.sleep(20)", "timeout", deadline=2)
        expect_limit(sandbox, candidate, "print('x' * 17000)", "output_limit")
        interrupted = False

        def stop_active():
            nonlocal interrupted
            if interrupted:
                return
            active = sandbox.checked("ps", "-q", "--filter", f"label={sandbox.owner}").decode().split()
            if active:
                interrupted = True
                sandbox.checked("kill", active[0])

        result = sandbox.execute(candidate, python("import time; time.sleep(20)"), guard=stop_active)
        assert interrupted and result.exit_code != 0
        print("unexpected container shutdown: PASS", flush=True)

        started = time.monotonic()

        def cancel():
            if time.monotonic() - started > 2:
                raise InterruptedError("synthetic deadline/cancellation")

        try:
            sandbox.execute(candidate, python("import time; time.sleep(20)"), guard=cancel)
        except InterruptedError:
            print("controller interrupted execution: PASS", flush=True)
        else:
            raise AssertionError("sandbox completed after cancellation")
        assert not sandbox.checked("ps", "-aq", "--filter", f"label={sandbox.owner}").strip()
        assert not sandbox.checked("volume", "ls", "-q", "--filter", f"label={sandbox.owner}").strip()
        print("owned containers and volumes cleaned up: PASS", flush=True)


if __name__ == "__main__":
    main()
