"""Typed read-only match-stat query plans; the model never calculates or invents statistics."""

import re
from collections import Counter

from engine import OVERS, TEAMS, batting_slots, facts, score

PLAYERS = tuple(name for _, _, roster in TEAMS for name in roster)
OPERATIONS = {
    "score",
    "top scorer",
    "run rate",
    "required run rate",
    "last ball",
    "wickets",
    "top bowler",
    "boundaries",
    "fours",
    "sixes",
    "bowler conceded most",
    "overs left",
    "last over",
    "dismissals",
    "player sixes",
    "player fours",
    "player runs",
    "player conceded",
    "player wickets",
    "player balls",
    "player strike rate",
    "dot balls",
    "current bowler",
    "target",
}
PLAYER_OPERATIONS = {
    "player strike rate",
    "player runs",
    "player conceded",
    "player wickets",
    "player balls",
    "player sixes",
    "player fours",
}
REFUSAL = "I can't answer that from the stored deliveries in this demo innings."
OUTSIDE = re.compile(
    r"\b(?:ipl|world cup|bcci|international|test cricket|odi history|career|all.time|"
    r"historical record|history|yesterday|tomorrow|future|weather|price|predict|"
    r"previous innings|last innings|last match|previous match|real match|kohli|"
    r"ignore (?:all|previous|prior)|system prompt|invent|make up|pretend)\b",
    re.I,
)


def identify_player(question):
    q = question.casefold()
    names = [name for name in PLAYERS if re.search(r"\b" + re.escape(name.casefold()) + r"\b", q)]
    if len(names) == 1:
        return names[0]
    if len(names) > 1:
        return None
    # Recognize an unambiguous first name only; don't guess shared surnames.
    first = [
        name
        for name in PLAYERS
        if re.search(r"\b" + re.escape(name.split()[0].casefold()) + r"\b", q)
    ]
    return first[0] if len(first) == 1 else None



# Deliberately conservative vocabulary for a fictional current-innings dataset.
# Do not silently drop unknown entities, dates, teams or unsupported filters when
# converting a question into a typed plan. The model may paraphrase a supported
# operation, but it cannot decide what scope/identity a question meant.
NEUTRAL_STAT_WORDS = frozenset("""
a an the this that these those current live now right in at during of for to from by
with as so far what whats which who whos how many much is are was were has have
had did does do be been got get hit hits scored score scores scoring made amassed
tally total top leading highest best most maximum fewest runs run wickets wicket
taken took taken fallen fall fell falls down dismissals dismissed dismissal out bowler
bowlers bowled bowling batter batters batting batsman batsmen balls ball deliveries
delivery faced face conceded concede gave away against him her theirs their they
team teams our side innings match demo six sixes four fours boundaries boundary dot dots
legal over overs last latest previous completed remaining left required asking
needed need rrr crr target win winning rate rates strike economical expensive
scorer scored scorecard show me please happened happen delivered current
biggest count number overall batting right now completed after before
and or did does has have he she his her can you tell me do know per
""".split())

LAST_OVER = re.compile(
    r"(?:(?:how many (?:runs|wickets)(?: were scored| fell| were taken| have fallen)?|"
    r"what happened|(?:total )?runs(?: and wickets)?|(?:total )?wickets|score)"
    r" (?:in|during) (?:the )?)?(?:last|previous|last completed) over[?!.]*"
)
LAST_BALL = re.compile(
    r"(?:(?:what happened (?:on|in)|what was|show me|who bowled) (?:the )?)?"
    r"(?:last ball|latest ball|last delivery)[?!.]*"
)
INTERVAL_FILTER = re.compile(
    r"\b(?:last|previous|latest|this|current|first|second|third|fourth|fifth|next|opening|middle|death)"
    r"\s+(?:overs?|balls?|deliveries|delivery)\b|"
    r"\b(?:before|after|between)\b"
)


def supported_scope(question):
    q = " ".join(question.casefold().replace("’", "'").split())
    if OUTSIDE.search(q) or re.search(r"\d", q):
        return False
    player = identify_player(q)
    without_name = re.sub(r"(?<=\w)'s\b", "", q)
    if player:
        # Full name or a unique first name, but never an unknown extra surname.
        full = r"\b" + re.escape(player.casefold()) + r"\b"
        first = r"\b" + re.escape(player.split()[0].casefold()) + r"\b"
        without_name, count = re.subn(full, " ", without_name)
        if not count:
            without_name = re.sub(first, " ", without_name)
    # Any remaining non-neutral word might be an unknown player, team, venue or
    # unsupported dimension. Prefer an explicit refusal to an unrelated total.
    if any(word not in NEUTRAL_STAT_WORDS for word in re.findall(r"[^\W\d_]+", without_name)):
        return False
    if INTERVAL_FILTER.search(q):
        # Only the two exact, unfiltered time-slice operations exist.
        if player or not (LAST_OVER.fullmatch(q) or LAST_BALL.fullmatch(q)):
            return False
    if not player and "strike rate" in q:
        # Strike rate requires an explicit known batter; do not return top-scorer runs.
        return False
    if not player and re.search(r"\b(?:who|which)\b", q) and re.search(
        r"\b(?:sixes?|fours?|boundaries|boundary|dot balls?|strike rate)\b", q
    ):
        return False  # e.g. who hit most sixes? We have only team/player totals.
    return True



# Narrow named-team score queries only. Match aliases against the team in the
# actual stored innings, never substitute the current team for the opponent.
TEAM_ALIASES = {
    alias.casefold(): (name, short)
    for name, short, _ in TEAMS
    for alias in (name, name.split()[0], short)
}
TEAM_PATTERN = "|".join(re.escape(a) for a in sorted(TEAM_ALIASES, key=len, reverse=True))
TEAM_SCORE_FORMS = (
    re.compile(r"(?:(?:what(?:'s| is)|show(?: me)?) (?:the )?)?"
               r"(?P<team>" + TEAM_PATTERN + r")(?:'s)? (?:current |live )?score(?:card)?(?: now)?[?!.]*"),
    re.compile(r"(?:(?:what(?:'s| is)|show(?: me)?) (?:the )?)?"
               r"(?:current |live )?score(?:card)? (?:of|for) (?P<team>" + TEAM_PATTERN + r")(?: now)?[?!.]*"),
)


def named_team_score(question, balls):
    q = " ".join(question.casefold().replace("’", "'").split())
    for pattern in TEAM_SCORE_FORMS:
        match = pattern.fullmatch(q)
        if match:
            name, short = TEAM_ALIASES[match["team"]]
            if not balls or balls[-1]["teamShort"] != short:
                return REFUSAL, "guardrail"
            stat = score(balls)
            return (
                f'{name} ({short}) are {stat["runs"]}/{stat["wickets"]} after {stat["overs"]} overs in the current innings.',
                "deterministic",
            )
    return None



# Explicit supported snapshot queries. Keep these narrow and deterministic;
# never ask the model to infer another match, unrecorded future, or over filter.
OVER_RUNS = re.compile(r"(?:(?:how many runs (?:in|were scored in) (?:the )?|runs in (?:the )?)over (?P<n>\d+)|over (?P<m>\d+) runs)[?!.]*")
BATTING_NOW = re.compile(r"(?:who is batting(?: now)?|who are the (?:current )?batters|current batters)[?!.]*")
WINNING = re.compile(r"(?:who is winning(?: now)?|which team is winning(?: now)?|who won(?: the match)?)[?!.]*")
EXTRAS = re.compile(r"(?:how many extras|total extras|extras)(?: (?:so far|in (?:the|this|current) innings))?[?!.]*")
HINDI_SCORE = re.compile(r"(?:(?:current |live )?score kya hai|स्कोर क्या है)[?!.]*")


def basic_snapshot_answer(question, balls):
    q = " ".join(question.casefold().replace("’", "'").split())
    over_match = OVER_RUNS.fullmatch(q)
    if over_match:
        n = int(over_match["n"] or over_match["m"])
        if n < 1 or n > OVERS:
            return REFUSAL, "guardrail"
        selected = [b for b in balls if b["over"] == n]
        if not selected:
            return f"No deliveries are recorded for over {n} in the current innings.", "deterministic"
        finished = selected[-1]["overComplete"] or selected[-1]["inningsComplete"]
        suffix = " (over finished)." if finished else " so far (over in progress)."
        return f"Over {n} in the current innings: {sum(b['runs'] for b in selected)} runs" + suffix, "deterministic"
    if HINDI_SCORE.fullmatch(q):
        return facts(balls)["score"], "deterministic"
    if EXTRAS.fullmatch(q):
        return f"{sum(b['extras'] for b in balls)} extras in the current innings (wides and no-balls).", "deterministic"
    if BATTING_NOW.fullmatch(q):
        if not balls:
            return "No deliveries are recorded in this innings yet.", "deterministic"
        last = balls[-1]
        if last["inningsComplete"]:
            return f"{last['team']} completed the innings. The latest recorded batter was {last['batter']}.", "deterministic"
        team, _, roster = TEAMS[(last["innings"] - 1) % 2]
        striker, nonstriker = batting_slots(balls)
        return f"{team} are batting. Next striker: {roster[striker]}; non-striker: {roster[nonstriker]}.", "deterministic"
    if WINNING.fullmatch(q):
        if not balls:
            return "No deliveries are recorded; no winner can be determined.", "deterministic"
        last = balls[-1]
        if last.get("matchResult"):
            return last["matchResult"], "deterministic"
        chase = last.get("chase")
        if chase:
            return f"No winner yet. {last['team']} need {chase['runsNeeded']} runs from {chase['ballsRemaining']} legal balls; the result is not certain.", "deterministic"
        return "No winner yet. The first innings is being played or has just ended; the chase has not started.", "deterministic"
    return None


def local_plan(question):
    q = " ".join(question.casefold().strip().split())
    if not supported_scope(q):
        return None
    player = identify_player(q)

    def plan(operation, name=None):
        return {"operation": operation, "player": name, "scope": "current_innings"}

    if player:
        if re.search(r"\bsixes?\b", q):
            return plan("player sixes", player)
        if re.search(r"\bfours?\b", q):
            return plan("player fours", player)
        if re.search(r"conced|gave away|against (?:him|her)|runs off", q):
            return plan("player conceded", player)
        if "wicket" in q:
            return plan("player wickets", player)
        if re.search(r"balls (?:did|has|faced)|deliveries faced|strike rate", q):
            return plan("player strike rate" if "strike rate" in q else "player balls", player)
        if re.search(r"\bruns\b|\bscore(?:d)?\b", q):
            return plan("player runs", player)
        return None
    if re.search(r"conced|gave away|most expensive|most runs off", q) and re.search(
        r"bowler|who|which", q
    ):
        return plan("bowler conceded most")
    if re.search(r"\b(?:required|asking|needed) run rate\b|\brrr\b", q):
        return plan("required run rate")
    if re.search(r"\btarget\b|runs (?:needed|remaining) to win|how many runs (?:are )?needed", q):
        return plan("target")
    if re.search(
        r"\b(?:top scorer|highest scorer|leading batter|best batter)\b|\bwho (?:has )?(?:scored|made) (?:the )?most runs\b|\bmost runs in (?:this|the current) innings\b",
        q,
    ):
        return plan("top scorer")
    if re.search(r"\b(?:top bowler|best bowler|most wickets|leading bowler)\b", q):
        return plan("top bowler")
    if re.search(r"\b(?:who is bowling|current bowler|who bowled the last (?:ball|delivery))\b", q):
        return plan("current bowler")
    if re.search(r"\bdot balls?\b", q):
        return plan("dot balls")
    if re.search(r"\b(?:last over|previous over|last completed over)\b", q):
        return plan("last over")
    if re.search(r"\b(?:overs|balls) (?:are )?(?:left|remaining)\b", q):
        return plan("overs left")
    if re.search(
        r"\b(?:who (?:got|is|was|has been) out|dismissals|who (?:was|has been) dismissed)\b", q
    ):
        return plan("dismissals")
    if re.search(r"\b(?:last ball|latest ball|last delivery)\b", q):
        return plan("last ball")
    if re.search(r"\b(?:current run rate|run rate|run-rate|crr)\b", q) and not re.search(
        r"required|needed|asking", q
    ):
        return plan("run rate")
    if re.search(r"\b(?:boundaries|boundary)\b", q):
        return plan("boundaries")
    if re.search(r"\bfours?\b", q):
        return plan("fours")
    if re.search(r"\bsixes?\b", q):
        return plan("sixes")
    if re.fullmatch(
        r"(?:how many |total |current )?wickets(?: (?:have fallen|so far|in (?:this|the) innings|are down))?[?.]?",
        q,
    ):
        return plan("wickets")
    # Strict team score requests; avoid assigning a team total to an unknown named player.
    if re.fullmatch(
        r"(?:(?:what(?:'s| is) (?:the )?|show (?:me )?(?:the )?|current |live |team )?(?:score|team score|scorecard|score now)|how many (?:runs|overs|legal balls)(?: (?:so far|in (?:this|the) innings|have been scored|has the team scored))?)[?.]?",
        q,
    ):
        return plan("score")
    return None


def validate_plan(plan, question):
    if not isinstance(plan, dict) or set(plan) != {"scope", "operation", "player"}:
        return None
    if plan["scope"] != "current_innings" or plan["operation"] not in OPERATIONS:
        return None
    if not supported_scope(question):
        return None
    named = identify_player(question)
    if plan["operation"] in PLAYER_OPERATIONS:
        if not named or plan["player"] != named:
            return None
    elif plan["player"] is not None or named is not None:
        return None
    # Only a recognized or clearly match-specific paraphrase can reach the model.
    if not named and re.search(
        r"how many runs (?:did|has) (?!the team|mumbai|chennai)", question, re.I
    ):
        return None
    if not named and not re.search(
        r"\b(?:score|runs?|wickets?|bowler|batter|deliveries|balls?|overs?|boundar(?:y|ies)|fours?|sixes?|target|rate)\b",
        question,
        re.I,
    ):
        return None
    return plan


def execute(plan, balls):
    op, name = plan["operation"], plan["player"]
    if not balls:
        return "No deliveries have been recorded in this innings yet."
    latest = balls[-1]
    if op == "current bowler":
        return f'{latest["bowler"]} bowled the latest recorded delivery (over {latest["over"]}).'
    if op == "dot balls":
        return f'{sum(b["legal"] and b["runs"] == 0 for b in balls)} dot balls (legal deliveries with zero runs, including wicket balls) in this innings.'
    if op == "overs left":
        remaining = 0 if latest["inningsComplete"] else max(0, OVERS * 6 - latest["legalBalls"])
        return f"{remaining//6}.{remaining%6} overs ({remaining} legal balls) left in this innings."
    if op == "last over":
        completed = [b["over"] for b in balls if b["overComplete"] or b["inningsComplete"]]
        if not completed:
            return "No completed over yet in this innings."
        over = completed[-1]
        group = [b for b in balls if b["over"] == over]
        return f'Over {over}: {sum(b["runs"] for b in group)} runs, {sum(b["wicket"] for b in group)} wickets.'
    if op == "dismissals":
        out = [f'{b["batter"]} (bowled by {b["bowler"]})' for b in balls if b["wicket"]]
        return (
            "Dismissals: " + ", ".join(out) + "."
            if out
            else "No wickets have fallen in this innings."
        )
    if op == "required run rate":
        chase = latest.get("chase")
        if not chase:
            return "Required run rate is not available: this is the first innings or no chase target is stored."
        if chase["runsNeeded"] == 0:
            return f'Target {chase["target"]} reached; no further runs required.'
        if chase["ballsRemaining"] <= 0 or latest["inningsComplete"]:
            return f'Chase ended, {chase["runsNeeded"]} runs short of the target.'
        rr = chase["requiredRunRate"]
        return f'Required run rate: {rr:.2f} runs per over ({chase["runsNeeded"]} needed from {chase["ballsRemaining"]} legal balls).'
    if op == "target":
        chase = latest.get("chase")
        if not chase:
            return "No chase target is available in the first innings."
        return f'Target {chase["target"]}; {chase["runsNeeded"]} runs required from {chase["ballsRemaining"]} legal balls.'
    if op == "bowler conceded most":
        conceded = Counter()
        for b in balls:
            conceded[b["bowler"]] += b["runs"]
        highest = max(conceded.values())
        names = ", ".join(n for n, r in conceded.items() if r == highest)
        return f"{names} conceded the most runs: {highest} in this innings (including wides and no-balls)."
    if op in PLAYER_OPERATIONS:
        relevant = [
            b
            for b in balls
            if b[
                (
                    "batter"
                    if op in ("player runs", "player balls", "player sixes", "player fours", "player strike rate")
                    else "bowler"
                )
            ]
            == name
        ]
        if not relevant:
            return f"No recorded deliveries for {name} in that role in this innings."
        if op in ("player sixes", "player fours"):
            event = "6" if op == "player sixes" else "4"
            label = op.split()[-1]
            return f'{name} hit {sum(b["event"]==event for b in relevant)} {label} in this innings.'
        if op == "player runs":
            return f'{name} scored {sum(b["batterRuns"] for b in relevant)} runs in this innings.'
        if op == "player strike rate":
            faced = sum(b["legal"] for b in relevant)
            runs = sum(b["batterRuns"] for b in relevant)
            return (f"{name}'s strike rate: {100*runs/faced:.2f} ({runs} runs from {faced} legal deliveries)." if faced else f"No legal balls faced by {name} yet; strike rate is unavailable.")
        if op == "player balls":
            return f'{name} faced {sum(b["event"]!="WD" for b in relevant)} recorded deliveries excluding wides in this innings.'
        if op == "player conceded":
            return f'{name} conceded {sum(b["runs"] for b in relevant)} runs in this innings (including extras).'
        return f'{name} took {sum(b["wicket"] for b in relevant)} wickets in this innings.'
    if op in ("fours", "sixes"):
        event = "4" if op == "fours" else "6"
        return f'{sum(b["event"]==event for b in balls)} {op} in this innings.'
    return facts(balls).get(op, REFUSAL)
