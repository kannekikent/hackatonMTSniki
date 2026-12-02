"""Canonical digest of a trusted candidate snapshot on POSIX."""

from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
import stat
import unicodedata


DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
REGULAR = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _discover(directory: int, prefix=(), aliases=None):
    if aliases is None:
        aliases = set()
    with os.scandir(directory) as entries:
        for entry in entries:
            parts = (*prefix, entry.name)
            info = entry.stat(follow_symlinks=False)
            mode = info.st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError(f"Not a regular file or directory: {parts!r}")
            if not prefix and entry.name == ".git":
                continue
            if "\\" in entry.name or any(unicodedata.category(char) == "Cc" for char in entry.name):
                raise ValueError(f"Ambiguous candidate path: {parts!r}")
            relative = "/".join(parts)
            key = unicodedata.normalize("NFC", relative).casefold()
            if key in aliases:
                raise ValueError(f"Aliased candidate path: {parts!r}")
            aliases.add(key)
            try:
                encoded = relative.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError(f"Candidate filename is not UTF-8: {parts!r}") from None
            if stat.S_ISDIR(mode):
                child = os.open(entry.name, DIRECTORY, dir_fd=directory)
                try:
                    yield from _discover(child, parts, aliases)
                finally:
                    os.close(child)
            else:
                yield encoded, parts, _identity(info)


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _hash_file(digest, root: int, encoded: bytes, parts: tuple[str, ...], identity):
    with ExitStack() as opened:
        directory = root
        for part in parts[:-1]:
            directory = os.open(part, DIRECTORY, dir_fd=directory)
            opened.callback(os.close, directory)
        fd = os.open(parts[-1], REGULAR, dir_fd=directory)
        opened.callback(os.close, fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or _identity(info) != identity:
            raise ValueError(f"Candidate file changed: {parts!r}")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        digest.update(info.st_size.to_bytes(8, "big"))
        size = 0
        while chunk := os.read(fd, 128 * 1024):
            size += len(chunk)
            digest.update(chunk)
        if size != info.st_size or _identity(os.fstat(fd)) != identity:
            raise ValueError(f"Candidate file changed: {parts!r}")


def candidate_digest(root: Path) -> str:
    """Hash sorted UTF-8 relative paths and file bytes, with unsigned BE lengths."""
    directory = os.open(root, DIRECTORY)
    try:
        entries = sorted(_discover(directory))
        digest = sha256()
        for encoded, parts, identity in entries:
            _hash_file(digest, directory, encoded, parts, identity)
        return digest.hexdigest()
    finally:
        os.close(directory)
