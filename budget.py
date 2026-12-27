"""Durable quota accounting. Each category has a non-borrowable rolling budget."""

import os
from storage import Connection
import time
from pathlib import Path

DAILY = {"commentary": 30, "moderation": 28, "qa": 20, "insight": 7, "probe": 5}
HOURLY = {"commentary": 2}
MINUTE = {"commentary": 1, "moderation": 4, "qa": 3, "insight": 1, "probe": 1}


class Budget:
    def __init__(self, path, rpm=8, rpd=90, tpm=7000, tpd=180000, url=None):
        self.rpm, self.rpd, self.tpm, self.tpd = rpm, rpd, tpm, tpd
        self.db=Connection(path,url)
        self.db.execute("CREATE TABLE IF NOT EXISTS llm_usage(ts DOUBLE PRECISION, purpose TEXT, tokens INTEGER)")
        self.db.execute("CREATE INDEX IF NOT EXISTS llm_usage_time ON llm_usage(ts)")

    def reserve(self, purpose, tokens, now=None):
        now = time.time() if now is None else now
        if purpose not in DAILY:
            return False
        with self.db.transaction():
            if self.db.postgres: self.db.execute("SELECT pg_advisory_xact_lock(2390405)")
            self.db.execute("DELETE FROM llm_usage WHERE ts<=?", (now - 86400,))
            per_day = self.db.execute(
                "SELECT COUNT(*),COALESCE(SUM(tokens),0) FROM llm_usage"
            ).fetchone()
            per_min = self.db.execute(
                "SELECT COUNT(*),COALESCE(SUM(tokens),0) FROM llm_usage WHERE ts>?", (now - 60,)
            ).fetchone()
            category_day = self.db.execute(
                "SELECT COUNT(*) FROM llm_usage WHERE purpose=?", (purpose,)
            ).fetchone()[0]
            category_min = self.db.execute(
                "SELECT COUNT(*) FROM llm_usage WHERE purpose=? AND ts>?", (purpose, now - 60)
            ).fetchone()[0]
            category_hour = self.db.execute(
                "SELECT COUNT(*) FROM llm_usage WHERE purpose=? AND ts>?", (purpose, now - 3600)
            ).fetchone()[0] if purpose in HOURLY else 0
            permitted = (
                per_day[0] < self.rpd
                and per_min[0] < self.rpm
                and per_day[1] + tokens <= self.tpd
                and per_min[1] + tokens <= self.tpm
                and category_day < DAILY[purpose]
                and category_min < MINUTE[purpose]
                and (purpose not in HOURLY or category_hour < HOURLY[purpose])
            )
            if permitted:
                self.db.execute("INSERT INTO llm_usage VALUES(?,?,?)", (now, purpose, tokens))
            return permitted

    def summary(self, now=None):
        now = time.time() if now is None else now
        rows = self.db.execute(
            "SELECT purpose,COUNT(*) FROM llm_usage WHERE ts>? GROUP BY purpose", (now - 86400,)
        ).fetchall()
        used = dict(rows)
        return {
            "dailyCap": self.rpd,
            "minuteCap": self.rpm,
            "reserved": DAILY,
            "hourlyCaps": HOURLY,
            "commentaryUsedLastHour": self.db.execute(
                "SELECT COUNT(*) FROM llm_usage WHERE purpose='commentary' AND ts>?", (now - 3600,)
            ).fetchone()[0],
            "usedLast24Hours": {k: used.get(k, 0) for k in DAILY},
            "totalLast24Hours": sum(used.values()),
        }


def default_budget():
    path = os.getenv("DATABASE_PATH", str(Path(__file__).parent / "data" / "krikbuzz.sqlite3"))
    path = ":memory:" if path == ":memory:" else str(Path(path).with_name("llm-budget.sqlite3"))
    return Budget(
        path,
        url=os.getenv("DATABASE_URL") if os.getenv("KRIKBUZZ_TEST_MODE")!="1" else None,
        rpm=min(8, max(1, int(os.getenv("LLM_MAX_REQUESTS_PER_MINUTE", "8")))),
        rpd=min(90, max(1, int(os.getenv("LLM_MAX_REQUESTS_PER_DAY", "90")))),
    )
