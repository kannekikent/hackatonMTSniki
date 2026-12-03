"""Docker execution for the local educational analytics project."""

from dataclasses import dataclass
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time
from uuid import uuid4


IMAGE = ("python:3.11.18-slim-bookworm@sha256:"
         "ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1")
CONTROL_LABEL = "mts.platform.sandbox=b03"
OPTIONS = (
    "--user", "65532:65532", "--network", "none", "--read-only", "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges", "--pids-limit", "64", "--memory", "512m",
    "--memory-swap", "512m", "--cpus", "1",
    "--ulimit", "fsize=2097152:2097152", "--ulimit", "core=0:0",
    "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
    "--log-driver", "none", "--entrypoint", "python",
    "--env", "PYTHONDONTWRITEBYTECODE=1", "--label", CONTROL_LABEL,
)
OUTPUT_FILES = {"metrics.json": 256 * 1024, "report.md": 1024 * 1024}
READ_OUTPUTS = """
import base64, json, os, stat, sys
root = os.open(sys.argv[1], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
results = {}
for name, limit in json.loads(sys.argv[2]).items():
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError('unsafe output file')
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError('output file too large')
        results[name] = base64.b64encode(data).decode('ascii')
print(json.dumps(results))
"""


class SandboxError(Exception):
    pass


class ExecutionLimit(SandboxError):
    pass


def noop():
    pass


def kill_process(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=5)


def capture(argv, *, env=None, cwd=None, timeout=30, limit=65536, guard=noop):
    """Bound combined subprocess output without waiting for a full pipe."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          start_new_session=True) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                output = bytearray()
                while selector.get_map() or process.poll() is None:
                    guard()
                    if time.monotonic() >= deadline:
                        raise ExecutionLimit("timeout")
                    for key, _ in selector.select(0.1):
                        data = os.read(key.fd, min(65536, limit + 1 - len(output)))
                        if not data:
                            selector.unregister(key.fileobj)
                            continue
                        output.extend(data)
                        if len(output) > limit:
                            raise ExecutionLimit("output_limit")
            return process.wait(), bytes(output)
        finally:
            if process.poll() is None:
                kill_process(process)


@dataclass(frozen=True)
class Execution:
    exit_code: int
    output: str
    files: dict[str, bytes]


def bind(source: Path, target: str) -> str:
    if (not source.is_absolute() or any(char in str(source) for char in ",\n\r")):
        raise SandboxError("invalid_mount")
    return f"type=bind,src={source},dst={target},readonly"


class DockerSandbox:
    def __init__(self, owner: Path | None = None):
        key = sha256(str(owner).encode()).hexdigest() if owner is not None else uuid4().hex
        self.owner = f"mts.platform.sandbox.owner={key}"
        self.env = {key: os.environ[key] for key in ("PATH", "HOME", "DOCKER_CONFIG", "DOCKER_CONTEXT")
                    if key in os.environ}
        if os.environ.get("DOCKER_HOST"):
            raise SandboxError("use_local_docker_context")
        endpoint = self.checked("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        if not endpoint.strip().startswith(b"unix:///"):
            raise SandboxError("local_docker_required")
        self.checked("image", "inspect", "--format", "{{.Id}}", IMAGE)

    def call(self, *args, **kwargs):
        return capture(["docker", *args], env=self.env, **kwargs)

    def checked(self, *args, **kwargs):
        code, output = self.call(*args, **kwargs)
        if code:
            raise SandboxError("docker_" + args[0] + "_failed")
        return output

    def remove(self, kind, name):
        args = ("rm", "-f", name) if kind == "container" else ("volume", "rm", name)
        code, output = self.call(*args, timeout=10)
        if code and b"no such" not in output.lower() and b"not found" not in output.lower():
            raise SandboxError("sandbox_cleanup_failed")

    def reap(self):
        for kind, args in (
            ("container", ("ps", "-aq", "--filter")),
            ("volume", ("volume", "ls", "-q", "--filter")),
        ):
            for name in self.checked(*args, f"label={self.owner}").decode().splitlines():
                if name:
                    self.remove(kind, name)

    def execute(self, candidate: Path, argv: tuple[str, ...], *, deadline=120,
                case: str | None = None, source: Path | None = None, guard=noop) -> Execution:
        """Only callers in the trusted controller construct argv and mounts."""
        if not argv or argv[0] != "python":
            raise SandboxError("python_only")
        if case not in {None, "primary", "variant", "empty", "tool"}:
            raise SandboxError("unknown_case")
        if (case in {"primary", "variant", "empty"}) != (source is not None):
            raise SandboxError("invalid_case_input")
        name = "mts-b03-" + uuid4().hex
        keeper, volume = name + "-reader", name + "-output"
        mounts = ["--mount", bind(candidate, "/candidate")]
        if source is not None:
            mounts.extend(("--mount", bind(source, f"/inputs/{case}.json")))
        try:
            if case is not None:
                self.checked("volume", "create", "--label", CONTROL_LABEL, "--label", self.owner,
                             "--opt", "type=tmpfs", "--opt", "device=tmpfs",
                             "--opt", "o=size=8m,mode=1777,nosuid,nodev,noexec", volume, guard=guard)
                mount = f"type=volume,source={volume},target=/outputs,volume-nocopy"
                self.checked("run", "-d", "--pull", "never", "--name", keeper, *OPTIONS,
                             "--label", self.owner, "--mount", mount + ",readonly", IMAGE, "-I", "-B", "-c",
                             "import time; time.sleep(600)", guard=guard)
                mounts.extend(("--mount", mount))

            self.checked("create", "--pull", "never", "--name", name, *OPTIONS, *mounts,
                         "--label", self.owner, "--workdir", "/candidate", IMAGE, *argv[1:], guard=guard)
            code, out = self.call("start", "-a", name, timeout=deadline, limit=16 * 1024, guard=guard)
            state = self.checked("inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}",
                                 name, guard=guard).decode().split()
            if state != ["exited", str(code)]:
                raise SandboxError("unverified_container_exit")
            files = {}
            if case is not None and code == 0:
                output = self.checked("exec", keeper, "python", "-I", "-B", "-c", READ_OUTPUTS,
                                      f"/outputs/{case}", json.dumps(OUTPUT_FILES),
                                      limit=2 * 1024 * 1024, timeout=10, guard=guard)
                wire = json.loads(output)
                if wire.keys() != OUTPUT_FILES.keys():
                    raise SandboxError("missing_outputs")
                files = {path: base64.b64decode(value, validate=True) for path, value in wire.items()}
            return Execution(code, out.decode("utf-8", errors="replace"), files)
        finally:
            # Remove the entire candidate cgroup even if attach timed out or the owner was cancelled.
            try:
                self.remove("container", name)
            finally:
                if case is not None:
                    try:
                        self.remove("container", keeper)
                    finally:
                        self.remove("volume", volume)
