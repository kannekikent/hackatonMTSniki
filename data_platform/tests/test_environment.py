import copy
import hashlib
import json
import unittest
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from data_platform.fixture import FIXTURE, SEED, encode, identifier, make_fixture
from data_platform.validation import POLICY, SCHEMA, feature_rows, split_ids, timestamp, validate


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_bytes())
        self.tables = self.data["tables"]

    def test_fixture_is_valid(self):
        validate(self.data)

    def test_schema_metadata_is_consistent(self):
        self.assertEqual(SCHEMA["dialect"], "c01-relational-v1")
        for name, spec in SCHEMA["tables"].items():
            self.assertIn(spec["primary_key"], spec["fields"])
            self.assertEqual(spec["fields"][spec["primary_key"]]["format"], "uuid")
            for fk in spec["foreign_keys"]:
                self.assertIn(fk["field"], spec["fields"])
                self.assertIn(fk["table"], SCHEMA["tables"])
            for fields in spec["unique"]:
                self.assertTrue(set(fields) <= set(spec["fields"]))

    def test_fixed_bytes_seed_and_manifest(self):
        manifest = json.loads(FIXTURE.with_name("manifest.json").read_text())
        rebuilt = encode(make_fixture())
        self.assertEqual(FIXTURE.read_bytes(), rebuilt)
        self.assertEqual(manifest["sha256"], hashlib.sha256(rebuilt).hexdigest())
        self.assertEqual(manifest["seed"], SEED)
        self.assertEqual(manifest["table_rows"], {k: len(v) for k, v in self.tables.items()})
        self.assertEqual(manifest["split_rows"], {k: len(v) for k, v in split_ids(self.data).items()})

    def test_another_seed_repeats_and_changes_data(self):
        other = make_fixture(SEED + 1)
        self.assertEqual(encode(other), encode(make_fixture(SEED + 1)))
        self.assertNotEqual(encode(other), encode(self.data))
        validate(other)

    def test_identifier_namespace_and_seed_validation(self):
        self.assertEqual(UUID(identifier(SEED, "user", 0)).version, 5)
        self.assertNotEqual(identifier(SEED, "user", 0), identifier(SEED, "click", 0))
        for seed in (-1, 2**32, True, 1.5):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                make_fixture(seed)

    def test_duplicate_primary_keys_rejected_for_every_table(self):
        for name in self.tables:
            data = copy.deepcopy(self.data)
            data["tables"][name].append(copy.deepcopy(data["tables"][name][0]))
            with self.subTest(table=name), self.assertRaisesRegex(ValueError, "duplicate"):
                validate(data)

    def test_foreign_keys_checked_for_every_relation(self):
        for name, spec in SCHEMA["tables"].items():
            for fk in spec["foreign_keys"]:
                data = copy.deepcopy(self.data)
                data["tables"][name][0][fk["field"]] = "00000000-0000-4000-8000-000000000000"
                with self.subTest(table=name, field=fk["field"]), self.assertRaisesRegex(ValueError, "foreign key"):
                    validate(data)

    def test_secondary_unique_keys(self):
        for name in ("impressions", "clicks", "events"):
            data = copy.deepcopy(self.data)
            extra = copy.deepcopy(data["tables"][name][0])
            extra[SCHEMA["tables"][name]["primary_key"]] = identifier(SEED, "extra", 0)
            data["tables"][name].append(extra)
            with self.subTest(table=name), self.assertRaisesRegex(ValueError, "duplicate"):
                validate(data)

    def test_unknown_fields_and_nullability(self):
        self.tables["impressions"][0]["clicked_24h"] = 1
        with self.assertRaisesRegex(ValueError, "fields"):
            validate(self.data)
        self.tables["impressions"][0].pop("clicked_24h")
        self.tables["users"][0]["interest"] = None
        with self.assertRaisesRegex(ValueError, "type"):
            validate(self.data)

    def test_all_enumerations_reject_unknown_values(self):
        for name, spec in SCHEMA["tables"].items():
            for field, rule in spec["fields"].items():
                if "enum" in rule:
                    data = copy.deepcopy(self.data)
                    data["tables"][name][0][field] = "unknown-category"
                    with self.subTest(table=name, field=field), self.assertRaisesRegex(ValueError, "enum"):
                        validate(data)

    def test_numeric_constraints(self):
        for value in (True, -1, 10**12 + 1, 1.5):
            self.tables["campaigns"][0]["budget_micros"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate(self.data)

    def test_timestamp_and_uuid_formats(self):
        for value in ("2026-11-01T00:00:00", "2026-11-01T00:00:00.000+05:00",
                      "2026-02-30T00:00:00.000Z", "2026-11-01T00:00:00Z"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                timestamp(value)
        self.tables["users"][0]["user_id"] = "not-a-uuid"
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_invalid_campaign_and_observation_intervals(self):
        self.tables["campaigns"][0]["ends_at"] = self.tables["campaigns"][0]["starts_at"]
        with self.assertRaisesRegex(ValueError, "campaign interval"):
            validate(self.data)
        data = make_fixture()
        data["observed_until"] = "2026-11-08T19:05:00.000Z"
        with self.assertRaisesRegex(ValueError, "future timestamp|unmatured"):
            validate(data)

    def test_click_before_show_and_outside_window(self):
        click = self.tables["clicks"][0]
        impression = next(r for r in self.tables["impressions"] if r["impression_id"] == click["impression_id"])
        for value in (impression["shown_at"], "2026-11-10T23:59:00.000Z"):
            click["clicked_at"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "click window"):
                validate(self.data)

    def test_auction_and_context_constraints(self):
        self.tables["rtb_requests"][0]["auction_status"] = (
            "lost" if self.tables["rtb_requests"][0]["auction_status"] == "won" else "won")
        with self.assertRaisesRegex(ValueError, "auction cardinality"):
            validate(self.data)
        data = make_fixture()
        data["tables"]["impressions"][0]["device"] = (
            "mobile" if data["tables"]["impressions"][0]["device"] == "desktop" else "desktop")
        with self.assertRaisesRegex(ValueError, "request context"):
            validate(data)

    def test_budget_and_conversion_constraints(self):
        self.tables["campaigns"][0]["budget_micros"] = 0
        with self.assertRaisesRegex(ValueError, "campaign budget"):
            validate(self.data)
        data = make_fixture()
        conversion = next(r for r in data["tables"]["events"] if r["event_type"] == "conversion")
        impression = next(r for r in data["tables"]["impressions"] if r["impression_id"] == conversion["impression_id"])
        conversion["occurred_at"] = impression["shown_at"]
        with self.assertRaisesRegex(ValueError, "conversion after click"):
            validate(data)

    def test_feature_allowlist_and_post_outcome_invariance(self):
        before = feature_rows(self.data)
        expected = set(POLICY["snapshot_features"]) | set(POLICY["derived_features"])
        self.assertTrue(all(set(row) == expected for row in before))
        self.assertFalse(expected & set(POLICY["excluded_predictors"]))
        self.tables["clicks"].clear()
        self.tables["events"].clear()
        for row in self.tables["impressions"]:
            row.update(billed_cost_micros=999, clicked_24h=1, click_probability=.99)
        self.assertEqual(before, feature_rows(self.data))

    def test_time_split_and_embargo(self):
        splits = split_ids(self.data)
        self.assertEqual({k: len(v) for k, v in splits.items()}, {"train": 80, "validation": 20, "test": 20})
        self.assertEqual(len(set().union(*map(set, splits.values()))), 120)
        windows = list(POLICY["splits"].values())
        for left, right in zip(windows, windows[1:]):
            self.assertGreaterEqual(timestamp(right["start"]) - timestamp(left["end"]), timedelta(hours=24))
        extra = copy.deepcopy(self.tables["impressions"][0])
        extra["shown_at"] = "2026-11-05T00:00:00.000Z"
        extra["impression_id"] = identifier(SEED, "embargo", 0)
        self.tables["impressions"].append(extra)
        self.assertNotIn(extra["impression_id"], sum(split_ids(self.data).values(), []))

    def test_empty_outcome_tables_and_empty_document(self):
        self.tables["clicks"].clear()
        self.tables["events"].clear()
        validate(self.data)
        with self.assertRaises(ValueError):
            validate({})


if __name__ == "__main__":
    unittest.main()
