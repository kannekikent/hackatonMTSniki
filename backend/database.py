from dataclasses import dataclass, field
import os
from pathlib import Path

import psycopg


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    name: str
    user: str
    password: str = field(repr=False)

    @classmethod
    def from_env(cls) -> "DatabaseSettings":
        try:
            port = int(os.environ.get("POSTGRES_PORT", "5432"))
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            raise RuntimeError("POSTGRES_PORT must be an integer from 1 to 65535") from None

        password_file = os.environ.get("POSTGRES_PASSWORD_FILE")
        if not password_file:
            raise RuntimeError("Set POSTGRES_PASSWORD_FILE to the local database secret")
        try:
            password = Path(password_file).read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, UnicodeError):
            raise RuntimeError("POSTGRES_PASSWORD_FILE must be a readable UTF-8 file") from None
        if not password or "\n" in password or "\x00" in password:
            raise RuntimeError("POSTGRES_PASSWORD_FILE must contain a single nonempty password")

        return cls(
            host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
            port=port,
            name=os.environ.get("POSTGRES_DB", "mts_platform"),
            user=os.environ.get("POSTGRES_USER", "mts_platform"),
            password=password,
        )

    def check(self) -> None:
        with psycopg.connect(
            host=self.host,
            port=self.port,
            dbname=self.name,
            user=self.user,
            password=self.password,
            connect_timeout=2,
            options="-c statement_timeout=1500",
            autocommit=True,
        ) as connection:
            connection.execute("SELECT 1").fetchone()
