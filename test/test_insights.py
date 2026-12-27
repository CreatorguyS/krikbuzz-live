import unittest, random
from unittest.mock import AsyncMock, patch
from engine import new_ball
from insights import full_overs, momentum, recap, coach, what_if
from copy import deepcopy
from ai import factual_insight


def make_data(n=80):
    rng = random.Random(19)
    balls = []
    innings = 1
    prev = []
    for seq in range(1, n + 1):
        b = new_ball(seq, innings, prev, rng)
        balls.append(b)
        prev.append(b)
        if b["inningsComplete"]:
            innings += 1
            prev = []
    return balls


class InsightsTests(unittest.TestCase):
    def test_momentum_current_innings_bounded_and_audit(self):
        balls = make_data()
        d = momentum(balls)
        self.assertEqual(d["asOfSeq"], balls[-1]["seq"])
        self.assertTrue(0 <= d["index"] <= 100)
        legal = 0
        recent = []
        for b in reversed([b for b in balls if b["innings"] == balls[-1]["innings"]]):
            recent.append(b)
            legal += b["legal"]
            if legal >= 6:
                break
        p = d["points"][-1]
        self.assertEqual(p["recentRuns"], sum(b["runs"] for b in recent))
        self.assertEqual(p["recentWickets"], sum(b["wicket"] for b in recent))
        self.assertEqual(p["recentLegal"], legal)
        self.assertTrue(all(0 <= point["index"] <= 100 for point in d["points"]))

    def test_exact_recap_range(self):
        balls = make_data()
        selected = balls[15:49]
        d = recap(selected, 15, 49)
        self.assertEqual(d["deliveries"], 34)
        self.assertEqual(d["throughSeq"], 49)
        self.assertEqual(d["runs"], sum(b["runs"] for b in selected))
        self.assertEqual(d["wickets"], sum(b["wicket"] for b in selected))
        self.assertEqual(d["fours"], sum(b["event"] == "4" for b in selected))
        self.assertTrue(all(15 < h["seq"] <= 49 for h in d["highlights"]))
        self.assertEqual(recap([], 49, 49)["deliveries"], 0)

    def test_what_if_exact_and_read_only(self):
        balls = make_data(150)
        actual = next(b for b in balls if b["wicket"])
        prefix = [b for b in balls if b["innings"] == actual["innings"] and b["seq"] <= actual["seq"]]
        original = deepcopy(prefix)
        result = what_if(prefix, "6")
        self.assertEqual(prefix, original)
        self.assertEqual(result["actual"]["score"], actual["score"])
        self.assertEqual(result["delta"]["runs"], 6)
        self.assertEqual(result["delta"]["wickets"], -1)
        self.assertEqual(result["hypothetical"]["score"]["legalBalls"], actual["score"]["legalBalls"])
        self.assertEqual(result["asOfSeq"], actual["seq"])
        self.assertEqual(result["source"], "deterministic-counterfactual")
        same = what_if(prefix, "W")
        self.assertEqual(same["delta"], {"runs": 0, "wickets": 0, "momentum": 0})
        self.assertEqual(same["actual"], same["hypothetical"])

    def test_what_if_chase_finish_and_invalid_event(self):
        class Fixed:
            def __init__(self, event): self.event = event
            def choices(self, *args): return [self.event]
        b = new_ball(1, 2, [], Fixed("1"), target=5)
        result = what_if([b], "6")
        self.assertEqual(result["actual"]["chase"]["runsNeeded"], 4)
        self.assertEqual(result["hypothetical"]["chase"]["runsNeeded"], 0)
        self.assertEqual(result["hypothetical"]["chase"]["state"], "target reached")
        self.assertIsNone(result["hypothetical"]["chase"]["requiredRunRate"])
        self.assertEqual(result["actual"]["chase"]["ballsRemaining"], 29)
        self.assertEqual(result["hypothetical"]["chase"]["ballsRemaining"], 29)
        wide = new_ball(1, 2, [], Fixed("WD"), target=5)
        for prefix, outcome in [([wide], "6"), ([b], "WD"), ([], "6")]:
            with self.assertRaises(ValueError): what_if(prefix, outcome)

    def test_empirical_probs_and_bias(self):
        overs = full_overs(make_data(150))
        hist = [
            {"bucket": "0-5", "actual": "11+", "points": 0},
            {"bucket": "0-5", "actual": "6-10", "points": 3},
            {"bucket": "6-10", "actual": "6-10", "points": 10},
        ]
        c = coach(overs, hist)
        self.assertEqual(c["sampleSize"], len(overs))
        self.assertAlmostEqual(sum(p["probability"] for p in c["probabilities"]), 1.0, places=3)
        self.assertEqual(c["personal"]["tooLow"], 2)
        self.assertEqual(c["personal"]["tooHigh"], 0)
        self.assertIn("underestimate", c["personal"]["tip"])
        self.assertIsNone(coach(overs, None)["personal"])
        self.assertIn("Too little", coach([], None)["advice"])


class SafeNarrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_reject_unverified_output(self):
        with patch("ai.complete", new=AsyncMock(return_value="Invented 400 runs")):
            text, source = await factual_insight(["6 runs in 3 legal deliveries"])
            self.assertEqual(text, "6 runs in 3 legal deliveries")
            self.assertEqual(source, "deterministic")
        with patch("ai.complete", new=AsyncMock(return_value="6 runs in 3 legal deliveries")):
            text, source = await factual_insight(["6 runs in 3 legal deliveries"])
            self.assertEqual(source, "llm")
