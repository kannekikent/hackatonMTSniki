"""Public smoke coverage, not the independent acceptance oracle."""
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("normalize", Path(__file__).parents[1]/"src/normalize.py")
normalization = importlib.util.module_from_spec(spec); spec.loader.exec_module(normalization)


class PipelineSmokeTests(unittest.TestCase):
    def test_utc_timestamp(self):
        self.assertEqual(normalization.utc("2026-11-01T12:05:00.000Z").utcoffset().total_seconds(), 0)

    def test_offset_timestamp_rejected(self):
        with self.assertRaises(ValueError): normalization.utc("2026-11-01T12:05:00.000+05:00")


if __name__ == "__main__": unittest.main()
