"""Evidence-only fan intelligence. Algorithms never assume a real-world match probability."""

from collections import Counter, defaultdict, deque
from engine import BUCKETS, OVERS, bucket, score


def summarize_over(group):
    first, last = group[0], group[-1]
    return {
        "innings": first["innings"],
        "over": first["over"],
        "runs": sum(b["runs"] for b in group),
        "wickets": sum(b["wicket"] for b in group),
        "legal": sum(b["legal"] for b in group),
        "complete": bool(last["overComplete"] or last["inningsComplete"]),
        "startSeq": first["seq"],
        "endSeq": last["seq"],
    }


def grouped_overs(balls):
    groups = defaultdict(list)
    for b in balls:
        groups[(b["innings"], b["over"])].append(b)
    return [summarize_over(g) for _, g in sorted(groups.items())]


def full_overs(balls):
    return [o for o in grouped_overs(balls) if o["complete"] and o["legal"] > 0]


def momentum(balls):
    """Plot a descriptive batting-pressure indicator, not a win-probability model.
    Each point uses up to six most recent legal deliveries, resetting each innings.
    Normalize runs to six legal balls with minimum 3-ball sample for early stability,
    penalize each wicket in the same window. 50 neutral; baseline is 6 RPO.
    """
    segments = []
    if not balls:
        return {
            "asOfSeq": 0,
            "index": 50,
            "label": "Waiting",
            "points": [],
            "reason": "No delivery data available.",
            "turningPoints": [],
            "options": [],
        }
    balls = [b for b in balls if b["innings"] == balls[-1]["innings"]]
    for j, b in enumerate(balls):
        k = j
        legal = 0
        while k >= 0:
            legal += balls[k]["legal"]
            if legal >= 6:
                break
            k -= 1
        recent = balls[max(0, k) : j + 1]
        runs = sum(x["runs"] for x in recent)
        wickets = sum(x["wicket"] for x in recent)
        rate = round(runs * 6 / max(3, legal), 1)
        value = round(max(0, min(100, 50 + 5 * (rate - 6) - 13 * wickets)))
        segments.append(
            {
                "seq": b["seq"],
                "over": b["over"],
                "ball": b["ball"],
                "event": b["event"],
                "legal": b["legal"],
                "index": value,
                "recentRuns": runs,
                "recentWickets": wickets,
                "recentLegal": legal,
                "rate": rate,
            }
        )
    p = segments[-1]
    label = (
        "Batting surge"
        if p["index"] >= 65
        else "Bowling pressure" if p["index"] <= 35 else "Balanced"
    )
    turning = []
    for prev, cur in zip(segments, segments[1:]):
        delta = cur["index"] - prev["index"]
        if abs(delta) >= 10:
            turning.append(
                {
                    **cur,
                    "delta": delta,
                    "why": f'Delivery {cur["over"]}.{cur["ball"]} ({cur["event"]}) moved the indicator {delta:+d} points.',
                }
            )
    turning = sorted(turning, key=lambda x: abs(x["delta"]), reverse=True)[:3]
    reason = f'{p["recentRuns"]} runs, {p["recentWickets"]} wickets across {p["recentLegal"]} recent legal deliveries; stabilized rate {p["rate"]} RPO.'
    options = [f"{label}: {reason}", f"Current indicator {p['index']}/100. {reason}"]
    if turning:
        options.append(f"Biggest swing: {turning[0]['why']} {reason}")
    return {
        "asOfSeq": p["seq"],
        "index": p["index"],
        "label": label,
        "points": segments[-30:],
        "reason": reason,
        "turningPoints": turning,
        "options": options,
    }


def recap(balls, since, until):
    """Single-pass, bounded highlights and per-player totals over the exact interval."""
    count = runs = wickets = fours = sixes = completed = innings = 0
    bats = Counter()
    highlights = deque(maxlen=6)
    last = None
    for b in balls:
        count += 1
        runs += b["runs"]
        wickets += b["wicket"]
        fours += b["event"] == "4"
        sixes += b["event"] == "6"
        completed += bool(b["overComplete"] or b["inningsComplete"])
        innings += last is None or last["innings"] != b["innings"]
        bats[b["batter"]] += b["batterRuns"]
        if b["wicket"] or b["event"] == "6" or b["inningsComplete"]:
            kinds = []
            if b["wicket"]:
                kinds.append("Wicket")
            if b["event"] == "6":
                kinds.append("Six")
            if b["inningsComplete"]:
                kinds.append("Innings ended")
            highlights.append(
                {
                    "seq": b["seq"],
                    "innings": b["innings"],
                    "over": b["over"],
                    "ball": b["ball"],
                    "kind": " · ".join(kinds),
                    "text": b.get("commentary", "Delivery recorded"),
                }
            )
        last = b
    if last is None:
        return {
            "fromSeq": since,
            "throughSeq": until,
            "deliveries": 0,
            "runs": 0,
            "wickets": 0,
            "fours": 0,
            "sixes": 0,
            "oversCompleted": 0,
            "inningsSeen": 0,
            "highlights": [],
            "summary": "No deliveries were missed.",
            "options": [],
        }
    top = max(bats.values())
    leaders = [name for name, r in bats.items() if r == top]
    summary = f"{count} deliveries: {runs} runs, {wickets} wickets and {fours+sixes} boundaries across {innings} innings."
    options = [
        summary,
        f"{summary} Latest replay score: {last['teamShort']} {last['score']['runs']}/{last['score']['wickets']}.",
    ]
    return {
        "fromSeq": since,
        "throughSeq": until,
        "deliveries": count,
        "runs": runs,
        "wickets": wickets,
        "fours": fours,
        "sixes": sixes,
        "oversCompleted": completed,
        "inningsSeen": innings,
        "topBatter": {"names": leaders[:4], "runs": top},
        "lastScore": last["score"],
        "teamShort": last["teamShort"],
        "highlights": list(highlights),
        "summary": summary,
        "options": options,
    }


def coach(overs, history, next_over=None):
    """Empirical next-over distribution using add-one smoothing; not betting or future certainty."""
    selected = overs[-120:]
    context = "last 120 completed overs"
    if next_over is not None:
        phase = lambda o: "opening" if o == 1 else "late" if o >= 5 else "middle"
        matched = [o for o in selected if phase(o["over"]) == phase(next_over)]
        if len(matched) >= 8:
            selected = matched
            context = phase(next_over) + "-phase completed overs"
        else:
            context += " (too few same-phase samples)"
    counts = Counter(bucket(o["runs"]) for o in selected)
    n = len(selected)
    probs = [
        {"bucket": b, "count": counts[b], "probability": round((counts[b] + 1) / (n + 3), 4)}
        for b in BUCKETS
    ]
    best = max(probs, key=lambda p: p["probability"]) if n >= 3 else None
    advice = (
        f"{best['bucket']} was the most frequent bucket in the sample. This is a historical pattern, not a guarantee."
        if best
        else "Too little completed-over history for a recommendation. Treat all buckets as open."
    )
    if best and sum(p["probability"] == best["probability"] for p in probs) > 1:
        advice = "Several buckets are tied in the sample. There is no clear historical favorite."
    personal = None
    if history is not None:
        total = len(history)
        exact = sum(p["points"] == 10 for p in history)
        adjacent = sum(p["points"] == 3 for p in history)
        low = high = 0
        for p in history:
            if p.get("actual") not in BUCKETS:
                continue
            diff = BUCKETS.index(p["bucket"]) - BUCKETS.index(p["actual"])
            if diff < 0:
                low += 1
            if diff > 0:
                high += 1
        personal = {
            "scored": total,
            "exact": exact,
            "adjacent": adjacent,
            "accuracy": round(exact / total * 100, 1) if total else None,
            "tooLow": low,
            "tooHigh": high,
            "tip": "Not enough personal history yet. Make a prediction to start your coaching profile.",
        }
        if low > high and low >= 2:
            personal["tip"] = (
                "You often underestimate runs. Compare your next pick with the higher historical bucket."
            )
        elif high > low and high >= 2:
            personal["tip"] = (
                "You often overestimate runs. Compare your next pick with the lower historical bucket."
            )
        elif total:
            personal["tip"] = "No consistent directional bias yet. Track your next few predictions."
    return {
        "sampleSize": n,
        "sampleContext": context,
        "probabilities": probs,
        "advice": advice,
        "personal": personal,
        "method": "Add-one smoothing on the last 120 completed overs; includes synthetic matches only.",
    }


# Counterfactuals change one legal delivery and freeze the timeline immediately
# after it. They are not simulations of the rest of the match.
WHAT_IF_OUTCOMES = ("0", "1", "2", "3", "4", "6", "W")


def what_if(prefix, outcome):
    if not prefix or outcome not in WHAT_IF_OUTCOMES:
        raise ValueError("Choose a recorded legal ball and a valid alternative.")
    actual_ball = prefix[-1]
    if not actual_ball["legal"]:
        raise ValueError("Choose a legal delivery; wides/no-balls change legal-ball counting.")
    if any(b["innings"] != actual_ball["innings"] for b in prefix):
        raise ValueError("The selected snapshot must contain a single innings.")
    alt = dict(actual_ball, event=outcome, runs=int(outcome) if outcome.isdigit() else 0,
               batterRuns=int(outcome) if outcome.isdigit() else 0, extras=0,
               wicket=int(outcome == "W"), legal=1)
    before = prefix[:-1]
    target = (actual_ball.get("chase") or {}).get("target")

    def snapshot(balls):
        st = score(balls)
        pressure = momentum(balls)["index"]
        chase = None
        if target is not None:
            remaining = max(0, OVERS * 6 - st["legalBalls"])
            needed = max(0, target - st["runs"])
            ending = needed == 0 or remaining == 0 or st["wickets"] >= 10
            chase = {"target": target, "runsNeeded": needed, "ballsRemaining": remaining,
                     "requiredRunRate": round(needed * 6 / remaining, 2) if not ending else None,
                     "state": "target reached" if needed == 0 else "innings ended" if ending else "chase active"}
        return {"score": st, "momentum": pressure, "chase": chase}

    actual = snapshot(prefix)
    hypothetical = snapshot(before + [alt])
    delta = {"runs": hypothetical["score"]["runs"] - actual["score"]["runs"],
             "wickets": hypothetical["score"]["wickets"] - actual["score"]["wickets"],
             "momentum": hypothetical["momentum"] - actual["momentum"]}
    return {"source": "deterministic-counterfactual", "asOfSeq": actual_ball["seq"],
            "innings": actual_ball["innings"], "over": actual_ball["over"], "ball": actual_ball["ball"],
            "batter": actual_ball["batter"], "bowler": actual_ball["bowler"], "team": actual_ball["teamShort"],
            "actualEvent": actual_ball["event"], "alternativeEvent": outcome,
            "beforeScore": score(before), "actual": actual, "hypothetical": hypothetical, "delta": delta,
            "assumption": "Only this legal delivery changes. The comparison ends here; later deliveries, strike rotation and the real match are not modified. This is not a win forecast."}
