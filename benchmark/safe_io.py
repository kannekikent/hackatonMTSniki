"""Bounded data-only reads: no symlinks, special files, hardlinks or duplicate JSON keys."""
import hashlib
import json
import math
import os
import stat
from contextlib import contextmanager
from pathlib import Path

MAX_DATA = 128 * 1024 * 1024
MAX_REPORT = 1024 * 1024
MAX_METRICS = 512 * 1024
MAX_META = 256 * 1024


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def absolute(path):
    # Normalize caller-supplied roots lexically; root_fd still rejects symlinks.
    # Relative artifact paths use parts() and never allow dot/dot-dot segments.
    return Path(os.path.abspath(os.fspath(path)))


def parts(path):
    if not isinstance(path, str) or not path or "\\" in path or ":" in path:
        raise ValueError("invalid relative path")
    result = path.split("/")
    if any(p in ("", ".", "..") for p in result) or any(ord(c) < 32 for c in path):
        raise ValueError("invalid path segment")
    return result


@contextmanager
def root_fd(root):
    path = absolute(root)
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:]:
            new = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


def read_bytes(root, relative, limit):
    components = parts(relative)
    with root_fd(root) as root_handle:
        fd = os.dup(root_handle)
        try:
            for component in components[:-1]:
                new = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = new
            file_fd = os.open(components[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(file_fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                    raise ValueError("file type, links or size rejected")
                content = stream.read(limit + 1)
                if len(content) > limit:
                    raise ValueError("oversized file")
                return content
        finally:
            os.close(fd)


def decode_json(content):
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("nonfinite JSON constant")

    value = json.loads(content.decode("utf-8"), object_pairs_hook=object_pairs,
                       parse_constant=invalid_constant)

    def check(node, depth):
        if depth > 32:
            raise ValueError("JSON too deep")
        if type(node) is float and not math.isfinite(node):
            raise ValueError("nonfinite JSON number")
        if isinstance(node, dict):
            for child in node.values():
                check(child, depth + 1)
        elif isinstance(node, list):
            for child in node:
                check(child, depth + 1)
    check(value, 0)
    return value


def read_json(root, relative, limit=MAX_META):
    return decode_json(read_bytes(root, relative, limit))


def snapshot(root):
    """Local C02 evidence digest, not a replacement for B's GateReceipt digest."""
    hashes = {}
    modes = {}
    total = 0
    directories = 0
    with root_fd(root):
        def walk(directory, prefix=""):
            nonlocal total, directories
            directories += 1
            if directories > 128:
                raise ValueError("too many directories")
            with os.scandir(directory) as scanner:
                entries = []
                for entry in scanner:
                    if len(entries) >= 640:
                        raise ValueError("too many directory entries")
                    entries.append(entry)
            for entry in sorted(entries, key=lambda e: e.name):
                path = prefix + entry.name
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    raise ValueError("symlink rejected")
                if path == ".git" and stat.S_ISDIR(info.st_mode):
                    continue
                parts(path)
                if stat.S_ISDIR(info.st_mode):
                    walk(Path(directory) / entry.name, path + "/")
                elif stat.S_ISREG(info.st_mode):
                    if len(hashes) >= 512:
                        raise ValueError("too many files")
                    content = read_bytes(root, path, MAX_DATA)
                    total += len(content)
                    if total > 256 * 1024 * 1024:
                        raise ValueError("snapshot too large")
                    hashes[path] = sha256(content)
                    modes[path] = "100755" if info.st_mode & 0o111 else "100644"
                else:
                    raise ValueError("special file rejected")
        walk(absolute(root))
    # Length-prefixed relative path + binary per-file SHA256, sorted by path.
    digest = hashlib.sha256(b"c02-evidence-v1\x00")
    for path, file_hash in sorted(hashes.items()):
        raw = path.encode("utf-8")
        digest.update(len(raw).to_bytes(4, "big") + raw + bytes.fromhex(file_hash)
                      + modes[path].encode("ascii"))
    return {"sha256": digest.hexdigest(), "files": hashes, "modes": modes}


def separate_roots(candidate, evaluation):
    a, b = absolute(candidate), absolute(evaluation)
    if a == b or a in b.parents or b in a.parents:
        raise ValueError("candidate and evaluation roots overlap")
    with root_fd(a), root_fd(b):
        pass
    return a, b
