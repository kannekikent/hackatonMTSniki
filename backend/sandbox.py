"""Docker execution for local educational projects."""

from contextlib import contextmanager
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
ML_ARGV = {
    "train": ("python", "-I", "-B", "src/train.py", "--data-dir", "/inputs",
              "--output-dir", "/outputs/artifacts", "--report-dir", "/outputs/reports"),
    "predict": ("python", "-I", "-B", "src/predict.py", "--model", "/model/model.json",
                "--features", "/inputs/test_features.csv", "--output", "/outputs/predictions.csv"),
}
ML_TIMEOUT = {"train": 120, "predict": 30}
ML_FILES = {
    "train": {"artifacts/model.json": 512 * 1024, "artifacts/feature_manifest.json": 512 * 1024,
              "reports/metrics.json": 512 * 1024, "reports/report.md": 1024 * 1024},
    "predict": {"predictions.csv": 2 * 1024 * 1024},
}
OUTPUT_FILES = {"metrics.json": 256 * 1024, "report.md": 1024 * 1024}
ETL_FILES = {"artifacts/daily_campaign.csv": 2 * 1024 * 1024,
             "reports/metrics.json": OUTPUT_FILES["metrics.json"],
             "reports/report.md": OUTPUT_FILES["report.md"]}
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


READ_ETL_OUTPUTS = """
import base64, json, os, stat, sys
from contextlib import ExitStack

limits = json.loads(sys.argv[-1])
optional_dirs = {'artifacts', 'reports'} if sys.argv[1:-1] == ['c06'] else set()
directories = {name.split('/')[0] for name in limits if '/' in name}
root_files = {name for name in limits if '/' not in name}
result = {}
with ExitStack() as stack:
    root = os.open('/outputs', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    stack.callback(os.close, root)
    entries = set(os.listdir(root))
    required = directories | root_files
    if not required <= entries or not entries <= required | optional_dirs:
        raise ValueError('unexpected output directory')
    parents = {'': root}
    for folder in entries - root_files:
        parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
        stack.callback(os.close, parent)
        parents[folder + '/'] = parent
        if set(os.listdir(parent)) != {name.removeprefix(folder + '/') for name in limits
                                      if name.startswith(folder + '/')}:
            raise ValueError('unexpected output file')
    for path, limit in limits.items():
            folder, _, name = path.rpartition('/')
            parent = parents[folder + '/' if folder else '']
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                    raise ValueError('unsafe output file')
                data = stream.read(limit + 1)
                if len(data) > limit:
                    raise ValueError('output file too large')
                result[path] = base64.b64encode(data).decode('ascii')
print(json.dumps(result))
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

    @contextmanager
    def output_volume(self, guard=noop):
        name = "mts-b03-" + uuid4().hex
        keeper, volume = name + "-reader", name + "-output"
        mount = f"type=volume,source={volume},target=/outputs,volume-nocopy"
        try:
            self.checked("volume", "create", "--label", CONTROL_LABEL, "--label", self.owner,
                         "--opt", "type=tmpfs", "--opt", "device=tmpfs",
                         "--opt", "o=size=8m,mode=1777,nosuid,nodev,noexec", volume, guard=guard)
            # Its read-only mount keeps the same tmpfs alive across candidate exits.
            self.checked("run", "-d", "--pull", "never", "--name", keeper, *OPTIONS,
                         "--label", self.owner, "--mount", mount + ",readonly", IMAGE, "-I", "-B", "-c",
                         "import time; time.sleep(600)", guard=guard)
            yield keeper, mount
        finally:
            try:
                self.remove("container", keeper)
            finally:
                self.remove("volume", volume)

    def _execute(self, candidate, argv, mounts, deadline, guard, *, audit=None):
        if not argv or argv[0] != "python":
            raise SandboxError("python_only")
        name = "mts-b03-" + uuid4().hex
        try:
            container = self.checked("create", "--pull", "never", "--name", name, *OPTIONS,
                         "--mount", bind(candidate, "/candidate"), *mounts,
                         "--label", self.owner, "--workdir", "/candidate", IMAGE, *argv[1:], guard=guard)
            started = time.monotonic()
            code, out = self.call("start", "-a", name, timeout=deadline, limit=16 * 1024, guard=guard)
            state = self.checked("inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}",
                                 name, guard=guard).decode().split()
            if state != ["exited", str(code)]:
                raise SandboxError("unverified_container_exit")
            if audit is not None:
                image_id = self.checked("inspect", "--format", "{{.Image}}", name, guard=guard).decode().strip()
                audit.update(container_id=container.decode().strip(), image=IMAGE, image_id=image_id, exit_code=code,
                             elapsed_s=round(time.monotonic() - started, 3), timeout_s=deadline,
                             cpu=1, memory_mib=512, pids_limit=64)
            return code, out.decode("utf-8", errors="replace")
        finally:
            # Remove the entire candidate cgroup even if attach timed out or the owner was cancelled.
            self.remove("container", name)

    def _read_output(self, keeper, script, paths, *args, limit, guard):
        output = self.checked("exec", keeper, "python", "-I", "-B", "-c", script,
                              *args, json.dumps(paths), limit=limit, timeout=10, guard=guard)
        wire = json.loads(output)
        if wire.keys() != paths.keys():
            raise SandboxError("missing_outputs")
        return {path: base64.b64decode(value, validate=True) for path, value in wire.items()}

    def execute(self, candidate: Path, argv: tuple[str, ...], *, deadline=120,
                case: str | None = None, source: Path | None = None, guard=noop) -> Execution:
        """Only callers in the trusted controller construct argv and mounts."""
        if case not in {None, "primary", "variant", "empty", "tool"}:
            raise SandboxError("unknown_case")
        if (case in {"primary", "variant", "empty"}) != (source is not None):
            raise SandboxError("invalid_case_input")
        if case is None:
            code, out = self._execute(candidate, argv, (), deadline, guard)
            return Execution(code, out, {})
        mounts = ("--mount", bind(source, f"/inputs/{case}.json")) if source is not None else ()
        with self.output_volume(guard) as (keeper, mount):
            code, out = self._execute(candidate, argv, (*mounts, "--mount", mount), deadline, guard)
            files = self._read_output(keeper, READ_OUTPUTS, OUTPUT_FILES, f"/outputs/{case}",
                                      limit=2 * 1024 * 1024, guard=guard) if code == 0 else {}
            return Execution(code, out, files)

    def execute_etl(self, candidate, argv, *, case, source=None, volume=None, deadline=120, guard=noop):
        if case not in {"primary", "repeat", "shuffled", "variant", "empty", "conflict", "tool"}:
            raise SandboxError("unknown_case")
        if ((source is None) != (case == "tool") or (volume is not None and case not in {"primary", "repeat"})
                or (case == "repeat" and volume is None)):
            raise SandboxError("invalid_case_input")
        mounts = ("--mount", bind(source, f"/inputs/{case}")) if source is not None else ()
        if volume is None:
            with self.output_volume(guard) as local:
                return self._execute_etl(candidate, argv, case, mounts, local, deadline, guard)
        return self._execute_etl(candidate, argv, case, mounts, volume, deadline, guard)

    def _execute_etl(self, candidate, argv, case, mounts, volume, deadline, guard):
        keeper, mount = volume
        code, out = self._execute(candidate, argv, (*mounts, "--mount", mount), deadline, guard)
        if code == 0 or (code == 2 and case == "conflict"):
            limits = {} if case == "conflict" else ETL_FILES
            files = self._read_output(keeper, READ_ETL_OUTPUTS, limits, limit=5 * 1024 * 1024, guard=guard)
        else:
            files = {}
        return Execution(code, out, files)

    def execute_ml(self, runtime, argv, *, phase, deadline=None, guard=noop, audit=None):
        if phase not in ML_ARGV or tuple(argv) != ML_ARGV[phase]:
            raise SandboxError("invalid_ml_phase")
        if (runtime / "model").exists() != (phase == "predict"):
            raise SandboxError("invalid_model_mount")
        mounts = ["--mount", bind(runtime / "inputs", "/inputs")]
        if phase == "predict":
            mounts.extend(("--mount", bind(runtime / "model", "/model")))
        timeout = min(deadline, ML_TIMEOUT[phase]) if deadline is not None else ML_TIMEOUT[phase]
        with self.output_volume(guard) as (keeper, mount):
            code, text = self._execute(runtime, argv, (*mounts, "--mount", mount), timeout, guard, audit=audit)
            files = self._read_output(keeper, READ_ETL_OUTPUTS, ML_FILES[phase],
                                      limit=4 * 1024 * 1024, guard=guard) if code == 0 else {}
            return Execution(code, text, files)
