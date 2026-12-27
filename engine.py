"""Pure scoring functions; independently testable."""

import random
from collections import Counter

TEAMS = [
    (
        "Mumbai Meteors",
        "MM",
        [
            "Aarav Patel",
            "Rohan Verma",
            "Kabir Singh",
            "Dev Mehta",
            "Vihaan Rao",
            "Aditya Shah",
            "Arjun Nair",
            "Neel Das",
            "Yash Gupta",
            "Ishaan Roy",
            "Dhruv Jain",
        ],
    ),
    (
        "Chennai Comets",
        "CC",
        [
            "Karthik Rao",
            "Vikram Iyer",
            "Siddharth Kumar",
            "Aman Reddy",
            "Nikhil Menon",
            "Surya Das",
            "Manav Sen",
            "Ravi Kumar",
            "Akash Roy",
            "Rishi Nair",
            "Harsh Jain",
        ],
    ),
]
OVERS = 5
BUCKETS = ("0-5", "6-10", "11+")


def bucket(runs):
    return BUCKETS[0] if runs <= 5 else BUCKETS[1] if runs <= 10 else BUCKETS[2]


def points(guess, actual):
    d = abs(BUCKETS.index(guess) - BUCKETS.index(bucket(actual)))
    return 10 if d == 0 else 3 if d == 1 else 0


def score(balls):
    runs = sum(b["runs"] for b in balls)
    wickets = sum(b["wicket"] for b in balls)
    legal = sum(b["legal"] for b in balls)
    return {
        "runs": runs,
        "wickets": wickets,
        "legalBalls": legal,
        "overs": f"{legal//6}.{legal%6}",
        "runRate": round(runs * 6 / legal, 2) if legal else 0,
    }


def batting_slots(previous):
    # Reconstruct strike state (including end-of-over swaps) from stored deliveries.
    striker, nonstriker, next_batter = 0, 1, 2
    for b in previous:
        if b["wicket"]:
            striker, next_batter = next_batter, next_batter + 1
        elif b["batterRuns"] % 2:
            striker, nonstriker = nonstriker, striker
        if b["legal"] and b["legalBalls"] % 6 == 0:
            striker, nonstriker = nonstriker, striker
    return striker, nonstriker


def new_ball(seq, innings, previous, rng=random, target=None):
    before = score(previous)
    over = before["legalBalls"] // 6 + 1
    if over > OVERS or before["wickets"] >= 10:
        raise ValueError("Innings complete")
    team, short, names = TEAMS[(innings - 1) % 2]
    striker, nonstriker = batting_slots(previous)
    # A simple simulator: all no balls/wides are one penalty run with no bat runs.
    if over == 1:
        weights = [27, 31, 14, 3, 11, 4, 6, 3, 1]
    elif over >= OVERS:
        weights = [12, 23, 14, 4, 18, 14, 11, 3, 1]
    else:
        weights = [19, 31, 15, 4, 14, 7, 6, 3, 1]
    if (
        target is not None
        and (target - before["runs"]) * 6 / max(1, OVERS * 6 - before["legalBalls"]) > 10
    ):
        weights = [13, 22, 12, 4, 19, 16, 10, 3, 1]
    event = rng.choices(["0", "1", "2", "3", "4", "6", "W", "WD", "NB"], weights)[0]
    legal = event not in ("WD", "NB")
    wicket = int(event == "W")
    batter_runs = int(event) if event.isdigit() else 0
    extras = 0 if legal else 1
    runs = batter_runs + extras
    legal_total = before["legalBalls"] + int(legal)
    opponent = TEAMS[innings % 2][2]
    b = {
        "type": "ball",
        "matchId": "demo",
        "seq": seq,
        "innings": innings,
        "matchNumber": (innings + 1) // 2,
        "over": over,
        "ball": before["legalBalls"] % 6 + 1,
        "event": event,
        "runs": runs,
        "batterRuns": batter_runs,
        "extras": extras,
        "wicket": wicket,
        "legal": int(legal),
        "legalBalls": legal_total,
        "batter": names[striker],
        "bowler": opponent[10 - (over - 1) % 5],
        "team": team,
        "teamShort": short,
    }
    b["score"] = score(previous + [b])
    b["overComplete"] = bool(legal and legal_total % 6 == 0)
    b["inningsComplete"] = bool(
        legal_total >= OVERS * 6
        or b["score"]["wickets"] >= 10
        or (target is not None and b["score"]["runs"] >= target)
    )
    if target is not None:
        needed = max(0, target - b["score"]["runs"])
        remaining = max(0, OVERS * 6 - legal_total)
        b["chase"] = {
            "target": target,
            "runsNeeded": needed,
            "ballsRemaining": remaining,
            "requiredRunRate": round(needed * 6 / remaining, 2) if remaining else None,
        }
        if b["inningsComplete"]:
            b["matchResult"] = (
                f"{team} win by {10-b['score']['wickets']} " + ("wicket" if 10-b["score"]["wickets"] == 1 else "wickets")
                if needed == 0
                else ("Match tied" if needed == 1 else f"{TEAMS[0][0]} win by {needed-1} " + ("run" if needed == 2 else "runs"))
            )
    else:
        b["chase"] = None
    return b


def facts(balls):
    if not balls:
        return {
            "score": "The innings has not started.",
            "top scorer": "No batter has scored yet.",
            "last ball": "No delivery yet.",
            "run rate": "Run rate is not available until a legal delivery.",
            "wickets": "No wickets yet.",
            "top bowler": "No wickets have fallen.",
            "boundaries": "No boundaries yet.",
        }
    s = score(balls)
    bat = Counter()
    bowl = Counter()
    for b in balls:
        bat[b["batter"]] += b["batterRuns"]
        bowl[b["bowler"]] += b["wicket"]
    top = max(bat.values())
    names = ", ".join(n for n, v in bat.items() if v == top)
    bw = max(bowl.values())
    best = ", ".join(n for n, v in bowl.items() if v == bw)
    fours = sum(b["event"] == "4" for b in balls)
    sixes = sum(b["event"] == "6" for b in balls)
    last = balls[-1]
    return {
        "score": f'{last["teamShort"]} are {s["runs"]}/{s["wickets"]} after {s["overs"]} overs.',
        "top scorer": f"{names}: {top} runs in this innings.",
        "last ball": f'{last["batter"]}: {last["event"]} on delivery {last["over"]}.{last["ball"]} (sequence {last["seq"]}).',
        "run rate": f'{s["runRate"]:.2f} runs per over after {s["legalBalls"]} legal deliveries.',
        "wickets": f'{s["wickets"]} wickets have fallen in the current innings.',
        "top bowler": f"{best}: {bw} wickets in this innings." if bw else "No wickets have fallen.",
        "boundaries": f"{fours} fours and {sixes} sixes in this innings.",
    }
