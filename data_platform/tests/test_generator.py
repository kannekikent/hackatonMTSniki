import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from data_platform.fixture import FIXTURE, encode, make_fixture
from data_platform.generator import Config, generate, manifest
from data_platform.validation import SCHEMA, feature_rows, split_ids, validate


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.config = Config(impressions=120, users=12, campaigns=4)

    def test_seed_and_exact_bytes(self):
        first = generate(self.config)
        second = generate(self.config)
        self.assertEqual(encode(first), encode(second))
        self.assertEqual(manifest(self.config, first), manifest(self.config, second))
        other = generate(replace(self.config, seed=self.config.seed+1))
        self.assertNotEqual(encode(first), encode(other))
        validate(other)

    def test_c01_fixture_unchanged(self):
        raw = FIXTURE.read_bytes()
        self.assertEqual(raw, encode(make_fixture()))
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "2f47666738ba861ca3033db9ce9195807f663d4ebb5ba5b0c6f198f9c6f793b5")

    def test_sizes_integrity_utc_and_no_pii(self):
        data = generate(replace(self.config, impressions=3000))
        validate(data)
        self.assertEqual(len(data["tables"]["impressions"]), 3000)
        self.assertEqual(len(data["tables"]["rtb_requests"]), 3600)
        self.assertEqual(sum(map(len, split_ids(data).values())), 3000)
        for name, rows in data["tables"].items():
            self.assertTrue(all(set(row) == set(SCHEMA["tables"][name]["fields"]) for row in rows))
        self.assertFalse(any(word in encode(data).decode() for word in ('email', 'phone', 'address', 'cookie', 'ip_address')))
        self.assertNotIn("clicked_24h", feature_rows(data)[0])
        used = {row["campaign_id"] for row in data["tables"]["impressions"]}
        self.assertEqual(len(used), self.config.campaigns - 1)

    def test_controllable_missingness_and_anomaly(self):
        clean = generate(replace(self.config, impressions=3000, missing_rate=0.,
                                 anomaly_missing_rate=0., anomaly_ctr_multiplier=1.))
        self.assertTrue(all(row["publisher_category"] is not None for row in clean["tables"]["impressions"]))
        shifted = generate(replace(self.config, impressions=3000, missing_rate=0., anomaly_missing_rate=1.))
        missing = [row for row in shifted["tables"]["impressions"] if row["publisher_category"] is None]
        self.assertTrue(missing)
        self.assertTrue(all(row["shown_at"].startswith("2026-11-06") for row in missing))
        self.assertEqual(len({row["campaign_id"] for row in missing}), 1)
        all_missing = generate(replace(self.config, missing_rate=1., anomaly_missing_rate=1.))
        self.assertTrue(all(row["publisher_category"] is None for row in all_missing["tables"]["impressions"]))

    def test_minimal_dataset_valid(self):
        validate(generate(Config(impressions=1, users=1, campaigns=2)))

    def test_invalid_parameters(self):
        for field, value in (("seed", True), ("seed", -1), ("impressions", 0), ("impressions", 200001),
                             ("users", 0), ("campaigns", 1), ("missing_rate", float('nan')),
                             ("missing_rate", True), ("anomaly_missing_rate", 1.1),
                             ("anomaly_ctr_multiplier", float('inf'))):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                generate(replace(self.config, **{field: value}))

    def test_cli_reproduces_checksum(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "generated"
            result = subprocess.run([sys.executable, "-B", "-m", "data_platform.generator", "--mode", "smoke",
                                     "--output-dir", str(output)], capture_output=True, text=True, check=True)
            details = json.loads(result.stdout)
            self.assertEqual(details['sha256'], hashlib.sha256((output/'dataset.json').read_bytes()).hexdigest())
            self.assertEqual(details, json.loads((output/'manifest.json').read_text()))


if __name__ == '__main__':
    unittest.main()
