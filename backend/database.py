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

        return cls(
            host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
            port=port,
            name=os.environ.get("POSTGRES_DB", "mts_platform"),
            user=os.environ.get("POSTGRES_USER", "mts_app"),
            password=read_password("POSTGRES_PASSWORD_FILE"),
        )

    def connect(self, *, autocommit=False, timeout_ms=5000, row_factory=None):
        options = {"row_factory": row_factory} if row_factory else {}
        return psycopg.connect(
            host=self.host,
            port=self.port,
            dbname=self.name,
            user=self.user,
            password=self.password,
            connect_timeout=2,
            options=f"-c statement_timeout={timeout_ms} -c timezone=UTC",
            autocommit=autocommit,
            **options,
        )

    def check(self) -> None:
        with self.connect(autocommit=True, timeout_ms=1500) as connection:
            connection.execute("SELECT 1").fetchone()


def read_password(variable: str) -> str:
    password_file = os.environ.get(variable)
    if not password_file:
        raise RuntimeError(f"Set {variable} to the local database secret")
    try:
        password = Path(password_file).read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeError):
        raise RuntimeError(f"{variable} must be a readable UTF-8 file") from None
    if not password or "\n" in password or "\x00" in password:
        raise RuntimeError(f"{variable} must contain a single nonempty password")
    return password
