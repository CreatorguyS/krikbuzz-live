import asyncio
import random
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from pathlib import Path
from budget import Budget, DAILY
import ai
from engine import new_ball


class BudgetTests(unittest.TestCase):
    def test_reserve_by_category_daily_and_minute(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "quota.sqlite")
            b = Budget(path)
            for i in range(40):
                b.reserve("commentary", 300, now=1000 + i * 1801)
            now = 1000 + 39 * 1801
            self.assertEqual(b.summary(now=now)["usedLast24Hours"]["commentary"], 30)
            self.assertTrue(b.reserve("moderation", 300, now=now))
            self.assertTrue(b.reserve("qa", 300, now=now))
            self.assertTrue(b.reserve("probe", 300, now=now))
            reopened = Budget(path)
            self.assertEqual(reopened.summary(now=now)["usedLast24Hours"]["commentary"], 30)
            self.assertFalse(reopened.reserve("commentary", 300, now=now))
            self.assertTrue(reopened.reserve("commentary", 300, now=now + 86401))

    def test_hourly_limit_persists_across_restarts(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "quota.sqlite")
            b = Budget(path)
            self.assertTrue(b.reserve("commentary", 500, now=100))
            self.assertTrue(b.reserve("commentary", 500, now=1900))
            self.assertFalse(Budget(path).reserve("commentary", 500, now=1959))
            self.assertFalse(Budget(path).reserve("commentary", 500, now=2000))
            self.assertTrue(Budget(path).reserve("commentary", 500, now=3701))
            self.assertEqual(b.summary(now=3701)["commentaryUsedLastHour"], 2)

    def test_per_minute_and_no_borrowing(self):
        b = Budget(":memory:")
        self.assertTrue(b.reserve("commentary", 500, now=100))
        self.assertFalse(b.reserve("commentary", 500, now=101))
        for i in range(4):
            self.assertTrue(b.reserve("moderation", 500, now=101))
        self.assertFalse(b.reserve("moderation", 500, now=101))
        for i in range(3):
            self.assertTrue(b.reserve("qa", 500, now=101))
        self.assertFalse(b.reserve("probe", 500, now=101))
        self.assertEqual(sum(DAILY.values()), 90)


class MoreRegressions(unittest.IsolatedAsyncioTestCase):
    async def test_q_and_a_and_moderation(self):
        rng = random.Random(5)
        balls = []
        for seq in range(1, 22):
            balls.append(new_ball(seq, 1, balls, rng))
        with patch("ai.complete", new=AsyncMock(return_value=None)):
            for q, needle in [
                ("How many overs are left?", "legal balls"),
                ("How many sixes did Rohan Verma hit?", "sixes"),
                ("Who got out?", ""),
                ("How many runs in the last over?", "Over"),
                ("Who is bowling?", "latest recorded delivery"),
                ("How many dot balls?", "dot balls"),
                ("What is Aarav Patel's strike rate?", "strike rate"),
            ]:
                ans, source = await ai.answer(q, balls)
                self.assertEqual(source, "deterministic", q)
                self.assertIn(needle, ans)
            for bad in (
                "fuk you",
                "we will kill you after the match",
                "Dhruv is a Dick",
                "BSDK chutiye",
                "f.u.c.k you",
            ):
                self.assertFalse((await ai.moderate(bad))[0], bad)
            self.assertTrue((await ai.moderate("Chennai will kill them in the death overs"))[0])

    async def test_key_moment_only(self):
        base = {"event": "1", "wicket": 0, "overComplete": False, "inningsComplete": False}
        self.assertFalse(ai.key_moment(base))
        self.assertTrue(ai.key_moment({**base, "event": "6"}))
        self.assertTrue(ai.key_moment({**base, "wicket": 1}))
        self.assertTrue(ai.key_moment({**base, "overComplete": True}))
