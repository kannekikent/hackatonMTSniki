from dataclasses import asdict
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from contracts.types import ToolCall
from controller import runtime_error, usage_fields
from gate import PUBLIC_HINTS, rejected
from workspace import WorkspaceTools


class ToolChunkTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.port = WorkspaceTools(self.root, ("src/", "reports/"), Mock())

    def read(self, **args):
        return self.port.call(ToolCall("read_file", {"path": "public.txt"} | args))

    def test_legacy_read_can_return_entire_public_schema(self):
        public = (Path(__file__).resolve().parents[2] / "data_platform/schemas/advertising.json").read_bytes()
        (self.root / "public.txt").write_bytes(public)
        result = self.read()
        self.assertEqual(result.text.encode(), public)
        self.assertFalse(result.data["truncated"])

    def test_pages_use_exact_byte_offsets_and_never_split_utf8(self):
        source = "a" * 6999 + "Ж🙂" + "b" * 191000
        (self.root / "public.txt").write_text(source, encoding="utf-8")
        end = 0
        pages = []
        while end is not None:
            result = self.read(offset=end, limit=7000)
            self.assertTrue(result.ok)
            self.assertEqual(end, result.data["offset"])
            self.assertLessEqual(len(json.dumps(asdict(result), ensure_ascii=False).encode()), 8192)
            pages.append(result.text)
            end = result.data["next_offset"]
        self.assertEqual("".join(pages), source)
        self.assertFalse(self.read(offset=7000).ok)
        self.assertEqual(self.read(offset=len(source.encode())).text, "")

    def test_escaped_payload_is_bounded_even_for_many_control_characters(self):
        (self.root / "public.txt").write_text("\x01" * 10000)
        result = self.read()
        self.assertTrue(result.ok)
        self.assertLessEqual(len(json.dumps(asdict(result), ensure_ascii=False).encode()), 8192)
        self.assertEqual(result.data["next_offset"], len(result.text))
        self.assertTrue(result.data["truncated"])

    def test_invalid_args_ranges_files_and_paths(self):
        (self.root / "public.txt").write_text("ok")
        (self.root / ".env").write_text("synthetic")
        (self.root / "link").symlink_to("public.txt")
        (self.root / "directory-link").symlink_to(self.root, target_is_directory=True)
        (self.root / "grader.py").write_text("synthetic")
        for args in ({"offset": -1}, {"offset": 3}, {"offset": True}, {"offset": 1.5},
                     {"limit": 0}, {"limit": 7001}, {"limit": False}, {"limit": "10"},
                     {"length": 1}, {"path": "../public.txt"}, {"path": str(self.root / "public.txt")},
                     {"path": ".env"}, {"path": "link"}, {"path": "directory-link/public.txt"},
                     {"path": "grader.py"}):
            with self.subTest(args=args):
                self.assertFalse(self.read(**args).ok)
        (self.root / "public.txt").write_bytes(b"\xff")
        self.assertFalse(self.read().ok)

    def test_hardlinked_file_is_rejected(self):
        source = self.root / "public.txt"
        source.write_text("synthetic", encoding="utf-8")
        linked = self.root / "other.txt"
        os.link(source, linked)
        for path in (source, linked):
            result = self.read(path=path.name, offset=0, limit=4)
            self.assertFalse(result.ok)
            self.assertEqual(result.data, {"error": "path_not_allowed"})

    def test_small_page_cannot_stall_mid_character(self):
        (self.root / "public.txt").write_text("🙂Ж", encoding="utf-8")
        self.assertEqual(self.read(limit=1).data, {"error": "read_limit_splits_character"})
        first = self.read(limit=4)
        self.assertEqual(first.data, {"offset": 0, "total_bytes": 6, "next_offset": 4, "truncated": True})
        final = self.read(offset=first.data["next_offset"], limit=4)
        self.assertEqual(final.text, "Ж")
        self.assertEqual(final.data, {"offset": 4, "total_bytes": 6, "next_offset": None, "truncated": False})


class DiagnosticsTests(TestCase):
    def test_only_public_receipt_hints(self):
        for name in PUBLIC_HINTS:
            result = rejected("receipt", "a" * 64, name)
            self.assertFalse(result.passed)
            self.assertEqual(result.checks[0].name, name)
        self.assertEqual(runtime_error("private-path-or-token"), "agent_failed")
        self.assertEqual(runtime_error("incomplete_file_content"), "incomplete_file_content")

    def test_usage_keeps_numeric_provider_data_and_discards_messages(self):
        result = usage_fields({"attempt": 2, "ok": False, "seconds": .1, "prompt_tokens": 20,
                               "completion_tokens": None, "total_tokens": False,
                               "error": "rate_limited", "model": "private", "prompt": "private"})
        self.assertEqual(result, {"attempt": 2, "ok": False, "seconds": .1, "prompt_tokens": 20,
                                  "completion_tokens": None, "total_tokens": None, "error": "rate_limited"})
