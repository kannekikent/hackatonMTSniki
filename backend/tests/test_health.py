import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from psycopg import OperationalError

from database import DatabaseSettings
from main import app


class HealthTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        password_file = Path(directory) / "password"
        self.password = "unit@:/#test"
        password_file.write_text(self.password + "\n", encoding="utf-8")
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "POSTGRES_HOST": "db",
                    "POSTGRES_PORT": "5432",
                    "POSTGRES_DB": "mts_platform",
                    "POSTGRES_USER": "mts_platform",
                    "POSTGRES_PASSWORD_FILE": str(password_file),
                },
            )
        )
        self.connect = self.enterContext(patch("database.psycopg.connect"))
        self.client = self.enterContext(TestClient(app))

    def test_health_checks_database_and_closes_connection(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.connect.call_args.kwargs["host"], "db")
        self.assertEqual(self.connect.call_args.kwargs["password"], self.password)
        connection = self.connect.return_value.__enter__.return_value
        connection.execute.assert_called_once_with("SELECT 1")
        connection.execute.return_value.fetchone.assert_called_once()
        self.connect.return_value.__exit__.assert_called_once()

    def test_database_failure_omits_connection_details_and_recovers(self):
        self.connect.side_effect = OperationalError("private connection details")
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"code": "database_unavailable", "message": "PostgreSQL is unavailable."},
        )
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("private connection details", response.text)

        self.connect.side_effect = None
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_password_is_excluded_from_settings_repr(self):
        self.assertNotIn(self.password, repr(DatabaseSettings.from_env()))

    def test_invalid_port_has_a_clear_error(self):
        with patch.dict(os.environ, {"POSTGRES_PORT": "65536"}):
            with self.assertRaisesRegex(RuntimeError, "POSTGRES_PORT"):
                DatabaseSettings.from_env()

    def test_missing_password_file_setting_has_a_clear_error(self):
        with patch.dict(os.environ, {"POSTGRES_PASSWORD_FILE": ""}):
            with self.assertRaisesRegex(RuntimeError, "POSTGRES_PASSWORD_FILE"):
                DatabaseSettings.from_env()
