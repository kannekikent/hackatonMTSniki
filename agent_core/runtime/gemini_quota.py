"""Local accounting for the rates verified in the project's AI Studio dashboard."""

from contextlib import closing, contextmanager
from datetime import datetime
import os
from pathlib import Path
import sqlite3
import time
from zoneinfo import ZoneInfo

from agent_core.runtime.budget import AgentError


def pacific_day(timestamp):
    return datetime.fromtimestamp(timestamp, ZoneInfo("America/Los_Angeles")).date().isoformat()


class GeminiQuota:
    def __init__(self):
        try:
            self.path = Path(os.environ["GEMINI_QUOTA_PATH"])
            self.rpm, self.tpm, self.rpd = (int(os.environ[f"GEMINI_{name}"]) for name in ("RPM", "TPM", "RPD"))
            self.initial_day = os.environ["GEMINI_INITIAL_DAY"]
            self.initial_used = int(os.environ["GEMINI_INITIAL_USED"])
            if (not self.path.is_absolute() or min(self.rpm, self.tpm, self.rpd) <= 0
                    or not 0 <= self.initial_used <= self.rpd or self.initial_day > pacific_day(time.time())):
                raise ValueError
        except (KeyError, ValueError):
            raise AgentError("invalid_provider_configuration") from None

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, isolation_level="IMMEDIATE", timeout=3)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS gemini_calls (started REAL, day TEXT, tokens INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS gemini_blocked (day TEXT PRIMARY KEY)")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def remaining(self):
        day = pacific_day(time.time())
        with self.connection() as db:
            return self._remaining(db, day)

    def _remaining(self, db, day):
        if db.execute("SELECT 1 FROM gemini_blocked WHERE day = ?", (day,)).fetchone():
            return 0
        used = db.execute("SELECT COUNT(*) FROM gemini_calls WHERE day = ?", (day,)).fetchone()[0]
        if self.initial_day == day:
            used += self.initial_used
        return max(0, self.rpd - used)

    def reserve(self, tokens, budget, cancelled):
        if tokens > self.tpm:
            raise AgentError("rate_limited")
        while True:
            budget.check(cancelled)
            now = time.time()
            day = pacific_day(now)
            with self.connection() as db:
                if not self._remaining(db, day):
                    raise AgentError("rate_limited")
                recent = db.execute("SELECT started, tokens FROM gemini_calls WHERE started > ? ORDER BY started",
                                    (now - 60,)).fetchall()
                if len(recent) < self.rpm and tokens + sum(item[1] for item in recent) <= self.tpm:
                    row = db.execute("INSERT INTO gemini_calls VALUES (?, ?, ?)", (now, day, tokens)).lastrowid
                    db.commit()
                    return row
            budget.pause(max(0.1, recent[0][0] + 60 - now), cancelled)

    def settle(self, reservation, tokens):
        if type(tokens) is int and tokens >= 0:
            with self.connection() as db:
                db.execute("UPDATE gemini_calls SET tokens = ? WHERE rowid = ?", (tokens, reservation))
                db.commit()

    def block_today(self):
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO gemini_blocked VALUES (?)", (pacific_day(time.time()),))
            db.commit()
