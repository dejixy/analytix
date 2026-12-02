"""
In-game: SportyBet's live football (read on the laptop every 30 seconds) priced by the goals model.

Each game's chances come from its pre-match Pinnacle prices (read before kick-off): the goals model fits the two
scoring rates to them (engine/goals.py, as for the combo builder), and once the game is on only the goals still to
come are random, each side scoring at its rate for the time left:

    goals still to come ~ Poisson(rate × minutes left / 93)        93: 90 minutes and a typical stoppage
    final score = the score now + the goals still to come

Every full-match goals market SportyBet has open on the game (1X2, double chance, draw no bet, total goals, each
team's goals, both teams to score) is then priced on that final score, and its edge is the usual one:

    edge = odds × chance of winning + chance of a refund - 1

A bet is shown when it's at least 40% likely, at odds of 1.10 or more, with an edge from -2% (0% in lower leagues and
internationals) to +10%, the page's rules. Two checks keep out what the model can't see:
  - SportyBet's own live 1X2, with its margin taken out, must be within 8 points of the model's on every outcome:
    further apart, something happened the model doesn't know (a red card, an injury) and the game is left out
  - no game past 85 minutes (the prices are near certain and often suspended), at half-time the minute is 45, and
    extra time isn't priced (the markets are for 90 minutes)
"""
import math
import re

from engine import betting as B
from engine import goals as G

LIVE_CHANCE = 0.40              # shown: bets at least this likely (a refund counted), at odds of 1.10 or more
LIVE_ODDS_MIN = 1.10
LIVE_EDGE, LIVE_EDGE_LOW = -0.02, 0.0
REG_MIN = 93.0
LATE_MIN = 85.0
AGREE = 0.08                    # SportyBet's live 1X2 and the model's: at most this far apart on any outcome
FRESH_S = 120                   # live odds older than this aren't shown
MAX_LEFT = 9                    # goals still to come, each side, in the grid
PRE_KEEP_H = 4                  # a pre-match price is kept this long after kick-off
LIVE_KINDS = ("win", "dc", "dnb", "o15", "o25", "goals", "team", "btts")    # the full-match goals markets
SIMULATED = re.compile(r"\bsrl\b|simulated|e-?soccer|esports|virtual", re.I)   # SportyBet's computer-played games


def simulated(r: dict) -> bool:
    """A game no one plays: SportyBet's Simulated Reality League ("Coventry City Srl"), e-soccer and virtuals."""
    return any(SIMULATED.search(str(r.get(k) or "")) for k in ("home", "away", "league"))


def minute_of(live: dict) -> float | None:
    """Minutes played from SportyBet's clock ("34:12") and status ("1st half", "Half time", "2nd half"); None for
    extra time, penalties, a game not started or ended, or a clock that can't be read."""
    status = str(live.get("status") or "").strip().lower()
    if any(w in status for w in ("extra", "overtime", "penalt", "ended", "not start", "interrupt", "abandon", "postpone")):
        return None
    if status in ("ht", "halftime", "half time", "half-time", "pause") or ("half" in status and "time" in status):
        return 45.0
    played = str(live.get("played") or "").strip()
    try:
        mm, _, ss = played.partition(":")
        m = float(mm) + (float(ss) / 60 if ss else 0.0)
    except ValueError:
        return None
    if "1st" in status or status in ("h1", "first half"):
        m = min(m, 45.0)
    elif "2nd" in status or status in ("h2", "second half"):
        m = max(m, 45.0)
    return min(max(m, 0.0), REG_MIN)


def score_of(live: dict) -> tuple[int, int] | None:
    s = str(live.get("score") or "").replace("-", ":").split(":")
    try:
        h, a = int(s[0]), int(s[1])
    except (ValueError, IndexError):
        return None
    return (h, a) if h >= 0 and a >= 0 else None


def finals(lh: float, la: float, minute: float, h: int, a: int) -> dict[tuple[int, int], float]:
    """The chance of each final score: the score now plus each side's goals still to come."""
    left = max(0.0, (REG_MIN - minute) / REG_MIN)
    ph = [math.exp(-lh * left) * (lh * left) ** i / math.factorial(i) for i in range(MAX_LEFT + 1)]
    pa = [math.exp(-la * left) * (la * left) ** j / math.factorial(j) for j in range(MAX_LEFT + 1)]
    sh, sa = sum(ph), sum(pa)
    return {(h + i, a + j): x / sh * y / sa for i, x in enumerate(ph) for j, y in enumerate(pa)}


def chance(code: str, grid: dict) -> tuple[float, float]:
    """(chance of winning, chance of a refund) of a full-match goals market on the final-score grid."""
    win = void = 0.0
    for (hg, ag), p in grid.items():
        w = B.wins(code, hg, ag)
        if w is None:
            void += p
        elif w:
            win += p
    return win, void


def keep_prematch(store: dict, sharp: list[dict], now_ms: int) -> None:
    """Remember each game's pre-match sharp price (read before kick-off): a later read during the game would be an
    in-game price, and the game's pre-match one would be lost."""
    for s in sharp:
        if s.get("read_ms") and s["read_ms"] < s["t_ms"] and s["t_ms"] > now_ms - PRE_KEEP_H * B.HOUR:
            old = store.get(s["id"])
            if not old or old["read_ms"] <= s["read_ms"]:
                store[s["id"]] = s
    for k in [k for k, s in store.items() if s["t_ms"] < now_ms - PRE_KEEP_H * B.HOUR]:
        del store[k]


def price(rows: list[dict], prematch: list[dict]) -> dict:
    """Every live game priced: {"bets": [...] likeliest first (40%+), "games": n, "priced": n, "left_out": {why: n}}.
    rows: SportyBet's live games (football.parse_live: home, away, t_ms, league, odds, ids, live); simulated games
    aren't counted at all."""
    bets, left_out, priced, seen = [], {}, 0, {}
    rows = [r for r in rows if not simulated(r)]

    def skip(why):
        left_out[why] = left_out.get(why, 0) + 1

    for r in rows:
        live = r.get("live") or {}
        minute, score = minute_of(live), score_of(live)
        if minute is None or score is None:
            skip("not in normal time")
            continue
        if minute >= LATE_MIN:
            skip("past 85 minutes")
            continue
        s = B.match_fixture(r["home"], r["away"], r["t_ms"], prematch, within_h=3)
        if not s:
            skip("no pre-match Pinnacle price")
            continue
        fair1x2 = (B.devig(s["odds"]) if s.get("odds") else None) or s["fair"]
        po = B.goals_fair(s).get("O25")
        lh, la = G.fit(fair1x2["1"], fair1x2["X"], fair1x2["2"], po)
        grid = finals(lh, la, minute, *score)
        model = {m: chance(m, grid)[0] for m in ("1", "X", "2")}
        book = B.devig({m: r["odds"][m] for m in ("1", "X", "2")}) if all(r["odds"].get(m) for m in ("1", "X", "2")) else None
        if not book:
            skip("no live 1X2 on SportyBet to check against")
            continue
        if max(abs(model[m] - book[m]) for m in model) > AGREE:
            skip("SportyBet's live prices disagree with the model (a red card or injury?)")
            continue
        priced += 1
        low = bool(s.get("intl")) or s.get("league") in B.LOWER_LEAGUES
        for code, odds in r["odds"].items():
            if B.kind(code) not in LIVE_KINDS:
                continue
            win, void = chance(code, grid)
            edge = odds * win + void - 1
            bar = LIVE_EDGE_LOW if low else LIVE_EDGE
            key = f"{r.get('event') or s['id']}:{code}"
            seen[key] = {"odds": odds, "edge": edge, "p": win + void, "p_win": win, "p_void": void,     # still offered
                         "fair_odds": (1 - void) / win if win else None, "minute": round(minute), "score": list(score)}
            if odds < LIVE_ODDS_MIN or win >= 0.995 or win + void < LIVE_CHANCE:      # too short, decided, under 40%
                continue
            if not bar <= edge <= B.EDGE_MAX:
                continue
            bets.append({"key": key, "home": r["home"], "away": r["away"],
                         "league": s.get("league_name") or r.get("league", ""), "market": code, "odds": odds,
                         "p": win + void, "p_win": win, "p_void": void, "edge": edge,
                         "fair_odds": (1 - void) / win if win else None, "minute": round(minute), "score": list(score),
                         "kick_ms": r["t_ms"], "sel": (r.get("ids") or {}).get(code), "pre": fair1x2})
    bets.sort(key=lambda x: (-x["p"], -x["edge"]))
    return {"bets": bets, "games": len(rows), "priced": priced, "left_out": left_out, "seen": seen}


HOLD_MS = 3 * 60_000             # a bet that stops passing stays listed this long, greyed, with what changed


def hold(shown: dict, out: dict, now_ms: int, hold_ms: int = HOLD_MS) -> list[dict]:
    """The list the page shows, steady from one 30-second read to the next. A bet that passes now is "on". One that
    passed in the last 3 minutes but doesn't now stays greyed: "moved" (still offered, at its new odds and edge) or
    "off" (not offered now: SportyBet suspended it, or the game left the list). After 3 minutes without passing it goes.
    shown: {key: {"x": the bet as it last passed, "at": when}}, kept by the caller between reads."""
    on = {x["key"] for x in out["bets"]}
    for x in out["bets"]:
        shown[x["key"]] = {"x": x, "at": now_ms}
    rows = [{**x, "state": "on"} for x in out["bets"]]
    for k, s in list(shown.items()):
        if k in on:
            continue
        if now_ms - s["at"] > hold_ms:
            del shown[k]
            continue
        cur = (out.get("seen") or {}).get(k)
        rows.append({**s["x"], **cur, "state": "moved", "since_ms": s["at"]} if cur else {**s["x"], "state": "off", "since_ms": s["at"]})
    return rows
