"""Bounded UTF-8 reads from a controller-owned candidate checkout."""
from codecs import utf_8_decode
import json
import os
import stat

from benchmark.safe_io import MAX_DATA, root_fd
from contracts.types import ToolResult
from tool_feedback import ToolRejected


MAX_CHUNK = 7000
MAX_TOOL_RESULT = 8192
PROTECTED = {"grader", "grader.py", "private_eval", "hidden_tests", "secrets"}


def protected_path(path):
    return any(part.casefold().startswith(".") or part.casefold() in PROTECTED for part in path.split("/"))


def read_chunk(root, path, offset, limit):
    if protected_path(path) or any(part in {"", ".", ".."} for part in path.split("/")):
        raise ToolRejected("path_not_allowed")
    if (type(offset) is not int or not 0 <= offset <= MAX_DATA
            or type(limit) is not int or not 1 <= limit <= MAX_CHUNK):
        raise ToolRejected("invalid_arguments")
    components = path.split("/")
    with root_fd(root) as root_handle:
        parent = os.dup(root_handle)
        try:
            for part in components[:-1]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                os.close(parent)
                parent = child
            handle = os.open(components[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                info = os.fstat(handle)
                size = info.st_size
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or size > MAX_DATA:
                    raise ToolRejected("path_not_allowed")
                if offset > size:
                    raise ToolRejected("invalid_read_offset")
                length = min(limit, size - offset)
                raw = os.pread(handle, length, offset)
                after = os.fstat(handle)
                if len(raw) != length or (after.st_mtime_ns, after.st_size) != (info.st_mtime_ns, size):
                    raise ToolRejected("read_changed")
            finally:
                os.close(handle)
        finally:
            os.close(parent)

    # A cut final code point is returned with the next page. An offset supplied
    # inside a character or invalid UTF-8 encountered within a page is rejected.
    try:
        text, consumed = utf_8_decode(raw, "strict", offset + len(raw) == size)
    except UnicodeDecodeError:
        raise ToolRejected("invalid_utf8") from None
    if len(json.dumps(text, ensure_ascii=False).encode("utf-8")) > MAX_TOOL_RESULT - 256:
        # Keep the escaped JSON response within the runtime's default tool budget.
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            encoded = json.dumps(text[:middle], ensure_ascii=False).encode("utf-8")
            if len(encoded) > MAX_TOOL_RESULT - 256:
                high = middle - 1
            else:
                low = middle
        text = text[:low]
        consumed = len(text.encode("utf-8"))
    if raw and not consumed:
        raise ToolRejected("read_limit_splits_character")
    end = offset + consumed
    return ToolResult(True, text, {"offset": offset, "next_offset": end if end < size else None,
                                   "total_bytes": size, "truncated": end < size})
