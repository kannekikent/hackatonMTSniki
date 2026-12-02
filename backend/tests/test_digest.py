from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from digest import candidate_digest


class DigestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def write(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)

    def test_exact_framing_sorted_by_full_utf8_path(self):
        pairs = {"folder/file": b"inside", "folder-z": b"outside", "ё.txt": b"unicode", ".cache": b""}
        for name, body in reversed(list(pairs.items())):
            self.write(name, body)
        frame = bytearray()
        for path, body in sorted((path.encode(), body) for path, body in pairs.items()):
            frame.extend(len(path).to_bytes(8, "big") + path)
            frame.extend(len(body).to_bytes(8, "big") + body)
        self.assertEqual(candidate_digest(self.root), sha256(frame).hexdigest())
        first = candidate_digest(self.root)
        for name, body in pairs.items():
            (self.root / name).unlink()
            self.write(name, body)
        self.assertEqual(candidate_digest(self.root), first)

    def test_changes_deletions_and_git_metadata(self):
        self.write("code.py", b"a")
        self.write(".git/config", b"first")
        initial = candidate_digest(self.root)
        self.write(".git/config", b"second")
        self.assertEqual(candidate_digest(self.root), initial)
        self.write("code.py", b"b")
        self.assertNotEqual(candidate_digest(self.root), initial)
        (self.root / "code.py").unlink()
        self.assertEqual(candidate_digest(self.root), sha256(b"").hexdigest())

    def test_length_prefix_prevents_path_content_collision(self):
        self.write("ab", b"c")
        first = candidate_digest(self.root)
        (self.root / "ab").unlink()
        self.write("a", b"bc")
        self.assertNotEqual(candidate_digest(self.root), first)

    def test_rejects_ambiguous_path(self):
        self.write("one\\two", b"alias")
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            candidate_digest(self.root)

    def test_rejects_symlink_and_fifo(self):
        self.write("file", b"test")
        (self.root / ".git").symlink_to("file")
        with self.assertRaisesRegex(ValueError, "Not a regular"):
            candidate_digest(self.root)
        (self.root / ".git").unlink()
        os.mkfifo(self.root / "named-pipe")
        with self.assertRaisesRegex(ValueError, "Not a regular"):
            candidate_digest(self.root)


if __name__ == "__main__":
    unittest.main()
