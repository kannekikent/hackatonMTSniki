import hashlib
import os
from pathlib import Path

from psycopg import sql

from database import DatabaseSettings, read_password


MIGRATION_LOCK = 20917101


def migrate(settings: DatabaseSettings, app_password: str) -> None:
    with settings.connect(timeout_ms=30000) as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = 'mts_app'").fetchone():
            db.execute("CREATE ROLE mts_app")
        verifier = db.pgconn.encrypt_password(
            app_password.encode("utf-8"), b"mts_app", b"scram-sha-256",
        ).decode("ascii")
        db.execute(sql.SQL("""
            ALTER ROLE mts_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD {}
        """).format(sql.Literal(verifier)))
        database = sql.Identifier(settings.name)
        db.execute(sql.SQL("REVOKE CONNECT, CREATE, TEMPORARY ON DATABASE {} FROM PUBLIC").format(database))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO mts_app").format(database))
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("CREATE SCHEMA IF NOT EXISTS mts")
        db.execute("GRANT USAGE ON SCHEMA mts TO mts_app")
        db.execute("""
            CREATE TABLE IF NOT EXISTS mts.schema_migrations (
                version text PRIMARY KEY, sha256 text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
            )
        """)
        for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            previous = db.execute(
                "SELECT sha256 FROM mts.schema_migrations WHERE version = %s", (path.name,),
            ).fetchone()
            if previous:
                if previous[0] != digest:
                    raise RuntimeError(f"Applied migration changed: {path.name}")
                continue
            db.execute(content.decode("utf-8"))
            db.execute("INSERT INTO mts.schema_migrations VALUES (%s, %s)", (path.name, digest))


if __name__ == "__main__":
    try:
        migrate(DatabaseSettings.from_env(), read_password("APP_PASSWORD_FILE"))
    except Exception as error:
        # Keep PostgreSQL error text and the password-bearing SQL out of logs.
        raise SystemExit(f"Migration failed ({type(error).__name__})") from None
    print("Schema migrations applied.")
