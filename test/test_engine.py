import unittest, random
from engine import new_ball, score, points, bucket, OVERS
from ai import commentary_options, intent_for


class EngineTests(unittest.TestCase):
    def test_simulated_innings(self):
        previous = []
        rng = random.Random(17)
        while not previous or not previous[-1]["inningsComplete"]:
            b = new_ball(len(previous) + 1, 1, previous, rng)
            previous.append(b)
            self.assertEqual(b["score"], score(previous))
            self.assertEqual(b["runs"], b["batterRuns"] + b["extras"])
            self.assertEqual(b["legal"], int(b["event"] not in ("WD", "NB")))
            self.assertTrue(commentary_options(b))
        self.assertTrue(
            previous[-1]["legalBalls"] == OVERS * 6 or previous[-1]["score"]["wickets"] == 10
        )
        self.assertGreaterEqual(len(previous), previous[-1]["legalBalls"])

    def test_points(self):
        for runs, wanted in ((0, "0-5"), (5, "0-5"), (6, "6-10"), (10, "6-10"), (11, "11+")):
            self.assertEqual(bucket(runs), wanted)
            self.assertEqual(points(wanted, runs), 10)
        self.assertEqual(points("0-5", 10), 3)
        self.assertEqual(points("11+", 1), 0)

    def test_question_route(self):
        self.assertEqual(intent_for("Who is the top scorer?"), "top scorer")
        self.assertIsNone(intent_for("What will happen tomorrow?"))


if __name__ == "__main__":
    unittest.main()
