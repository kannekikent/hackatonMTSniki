"""Bounded B04 UTF-8 page tracking; dataset samples are never complete sources."""
from dataclasses import dataclass, field
from contracts.types import ToolCall
from .budget import AgentError


@dataclass
class FileRead:
    total: int
    next_offset: int = 0
    raw: bytearray = field(default_factory=bytearray)
    complete: bool = False


class ReadTracker:
    def __init__(self):
        self.files = {}
        self.incomplete = set()
        self.sampled = set()
        self.sampled_content = {}
        self.sample_bytes = 0
        self.bounded_artifacts = set()

    @staticmethod
    def dataset(path):
        return (path.startswith("data/") and path != "data/split_manifest.json") or path == "artifacts/predictions.csv"

    def request(self, call):
        if call.name != "read_file":
            return call
        args = dict(call.args)
        if args["path"] in self.bounded_artifacts:
            args["limit"] = min(args.get("limit", 1024), 1024)
            return ToolCall(call.name, args)
        if self.dataset(args["path"]):
            if self.sample_bytes >= 8192:
                raise AgentError("dataset_sample_budget_exceeded")
            args["limit"] = min(args.get("limit", 1024), 1024, 8192 - self.sample_bytes)
        else:
            args["limit"] = min(args.get("limit", 7000), 7000)
        return ToolCall(call.name, args)

    def observe(self, call, result, *, clipped=False):
        if call.name != "read_file" or not result.ok:
            return
        path = call.args["path"]
        raw = result.text.encode("utf-8")
        meta = result.data
        if path in self.bounded_artifacts:
            total, offset = meta.get("total_bytes"), meta.get("offset")
            if (type(total) is not int or total < 1 or type(offset) is not int or offset != 0
                    or not raw or len(raw) > 1024 or len(raw) > total or clipped):
                raise AgentError("invalid_read_metadata")
            self.sampled.add(path)
            return
        has_pages = any(k in meta for k in ("offset", "next_offset", "total_bytes"))
        if has_pages:
            offset, total, nxt, truncated = (meta.get(k) for k in ("offset", "total_bytes", "next_offset", "truncated"))
            end = offset + len(raw) if type(offset) is int else -1
            if (type(offset) is not int or offset != call.args.get("offset", 0)
                    or type(total) is not int or not 0 <= offset <= end <= total <= 128 * 1024 * 1024
                    or len(raw) > call.args.get("limit", 7000)
                    or type(truncated) is not bool or truncated != (end < total)
                    or (end < total and (type(nxt) is not int or nxt != end or not raw))
                    or (end == total and nxt is not None)):
                raise AgentError("invalid_read_metadata")
        if self.dataset(path):
            self.sample_bytes += len(raw)
            if self.sample_bytes > 8192 or len(raw) > call.args.get("limit", 1024):
                raise AgentError("dataset_sample_budget_exceeded")
            required = min(512, total) if has_pages else (512 if meta.get("truncated") else len(raw))
            if raw and len(raw) >= required and not clipped and call.args.get("offset", 0) == 0:
                self.sampled.add(path)
                self.sampled_content[path] = result.text
            return
        if clipped:
            self.incomplete.add(path)
            self.files.pop(path, None)
            return
        # Legacy B03 results remain accepted only for an unpaged complete read.
        if not has_pages:
            if meta.get("truncated") or call.args.get("offset", 0):
                self.incomplete.add(path)
                self.files.pop(path, None)
            else:
                self.files[path] = FileRead(len(raw), len(raw), bytearray(raw), True)
                self.incomplete.discard(path)
            return
        if total > 32768:
            self.incomplete.add(path)
            raise AgentError("source_read_limit_exceeded")
        if offset == 0:
            self.files[path] = FileRead(total)
        entry = self.files.get(path)
        if entry is None or entry.total != total or entry.next_offset != offset:
            raise AgentError("noncontiguous_file_read")
        entry.raw.extend(raw)
        entry.next_offset = end
        entry.complete = end == total
        if entry.complete:
            self.incomplete.discard(path)
        else:
            self.incomplete.add(path)

    def complete(self, path):
        return path in self.files and self.files[path].complete and path not in self.incomplete

    def written(self, path, text):
        raw = text.encode("utf-8")
        self.files[path] = FileRead(len(raw), len(raw), bytearray(raw), True)
        self.incomplete.discard(path)
