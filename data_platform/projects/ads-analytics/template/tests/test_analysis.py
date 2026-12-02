"""Public smoke tests, intentionally not a complete task oracle."""
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("analysis", Path(__file__).parents[1] / "src/analyze.py")
analysis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analysis)


class AnalysisSmokeTests(unittest.TestCase):
    def test_counts_delivered_rows(self):
        data = {"tables": {"impressions": [{}, {}, {}]}}
        self.assertEqual(analysis.analyze(data)["impressions"], 3)

    def test_empty_volume(self):
        self.assertEqual(analysis.analyze({"tables": {"impressions": []}})["impressions"], 0)


if __name__ == "__main__":
    unittest.main()
