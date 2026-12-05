"""
The NBA side of the bets suite: the same rollover, value bets, combo builder and in-game section as football's, on
SportyBet's NBA prices, with fair chances from ESPN's pre-game lines (free: moneyline, spread and total, from the
sportsbook ESPN shows, with its margin taken out). The rollover's legs: a winner, total points or a team's points
(over/under), the likeliest in the slot, a model-priced line counted 2 points less likely than a winner.

The model. A game's final margin (home minus away, overtime included) and total points are each roughly normal:

    margin ~ Normal(mu, 12.5)        mu: the spread, moved by how far the spread's own prices lean
    total  ~ Normal(t, 18)           t: the total line, moved the same way by the over/under prices
    each team's points ~ Normal((t ± mu) / 2, 12)

counted on whole points (a margin can't end level: overtime splits a tie). The winner comes straight from the
moneyline; the spread and total at ESPN's own lines straight from their prices; every other line (SportyBet shows a
ladder of them) from the normal curves, and is marked as the points model's.

In-game, only the points still to come are random: with a share f of the 48 minutes left,

    final margin = lead now + Normal(mu × f, 12.5 × √f)
    final total  = points now + Normal(t × f, 18 × √f)

Market codes (shared with the collector and the page):
    BW1 / BW2               home / away to win, overtime included
    BH1M55 / BH2P55         home -5.5 / away +5.5 (the line × 10)
    BO2245 / BU2245         total points over / under 224.5
    BT1O1185 / BT2U1155     home team over 118.5 / away team under 115.5
"""
import math
import re
from statistics import NormalDist

from engine import betting as B

_N = NormalDist()
SIGMA_M, SIGMA_T, SIGMA_TEAM = 12.5, 18.0, 12.0
GAME_MIN = 48.0
CODE = re.compile(r"^B(W[12]|H[12][MP]\d{1,3}|[OU]\d{3,4}|T[12][OU]\d{3,4})$")
KINDS = ("winner", "spread", "total", "team")
NIGHT_END_H = 9                  # an NBA night in Lagos runs to 09:00: the US games tip off 00:00-04:30 and end by 07:30
ROLL_MIN, ROLL_MAX = 1.20, 1.50
ROLL_KINDS = ("winner", "total", "team")      # the rollover: a winner, or total points or a team's points over/under
ROLL_MODEL_CUT = 0.02                         # a line priced by the points model counts 2 points less likely
ROLL_CHANCE = 0.70                            # no leg under 70% to win: a night with none is skipped
ROLL_SWAP = 0.01                              # an open leg is swapped before tip-off for one at least a point likelier
FLAT_MIN, FLAT_MAX, FLAT_EDGE = 1.20, 1.50, 0.02
LIVE_CHANCE, LIVE_ODDS_MIN = 0.40, 1.10      # in-game: bets at least 40% likely, at odds of 1.10 or more
LATE_LEFT_MIN = 3.0              # in-game: nothing in the last 3 minutes (fouls, timeouts: the clock isn't the game)
AGREE = 0.08                     # in-game: SportyBet's live winner price and the model's at most this far apart
SIMULATED = re.compile(r"\bsrl\b|simulated|e-?basket|esports|virtual|bskt cup", re.I)


# ── lines ────────────────────────────────────────────────────────────────────
def decimal(ml) -> float | None:
    """An American price as decimal odds: -150 → 1.667, +130 → 2.30."""
    try:
        ml = float(ml)
    except (TypeError, ValueError):
        return None
    if ml == 0:
        return None
    return 1 + (ml / 100 if ml > 0 else 100 / -ml)


def two_way(a, b) -> tuple[float, float] | None:
    """Two American prices → their fair chances (the margin taken out evenly)."""
    da, db = decimal(a), decimal(b)
    if not da or not db or da <= 1 or db <= 1:
        return None
    ia, ib = 1 / da, 1 / db
    return ia / (ia + ib), ib / (ia + ib)


def line(odds: dict) -> dict | None:
    """ESPN's pre-game odds (ingestion/intel.parse_event) → the model's numbers: {p_home, mu, t, spread, total,
    src}, or None without a moneyline. The spread's sign is checked against the moneyline's favourite."""
    ml = two_way(odds.get("home_ml"), odds.get("away_ml"))
    if not ml:
        return None
    p_home = ml[0]
    spread = odds.get("spread")
    if spread is not None and abs(spread) >= 1.5 and abs(p_home - 0.5) > 0.05 and (spread < 0) != (p_home > 0.5):
        spread = -spread                                       # the home side's line: negative when it's favoured
    cover = two_way(odds.get("spread_home_odds"), odds.get("spread_away_odds")) or (0.5, 0.5)
    if spread is not None:
        mu = -spread + SIGMA_M * _N.inv_cdf(min(max(cover[0], 0.02), 0.98))
    else:
        mu = SIGMA_M * _N.inv_cdf(min(max(p_home, 0.02), 0.98))
    total, t = odds.get("total"), None
    if total:
        over = two_way(odds.get("over_odds"), odds.get("under_odds")) or (0.5, 0.5)
        t = total + SIGMA_T * _N.inv_cdf(min(max(over[0], 0.02), 0.98))
    return {"p_home": p_home, "mu": mu, "t": t, "spread": spread, "total": total,
            "src": f"{odds.get('provider') or 'the sportsbook'}'s line on ESPN"}


# ── codes ────────────────────────────────────────────────────────────────────
def code_hcp(side: int, h: float) -> str:
    return f"BH{side}{'M' if h < 0 else 'P'}{int(round(abs(h) * 10))}"


def code_total(over: bool, t: float, team: int | None = None) -> str:
    return f"B{'' if team is None else f'T{team}'}{'O' if over else 'U'}{int(round(t * 10))}"


def parse(code: str) -> tuple | None:
    """("W", side) | ("H", side, line) | ("T", over, total) | ("TT", team, over, total), or None."""
    if not CODE.match(code or ""):
        return None
    c = code[1:]
    if c[0] == "W":
        return ("W", int(c[1]))
    if c[0] == "H":
        return ("H", int(c[1]), (-1 if c[2] == "M" else 1) * int(c[3:]) / 10)
    if c[0] == "T":
        return ("TT", int(c[1]), c[2] == "O", int(c[3:]) / 10)
    return ("T", c[0] == "O", int(c[1:]) / 10)


def kind(code: str) -> str | None:
    p = parse(code)
    return None if not p else {"W": "winner", "H": "spread", "T": "total", "TT": "team"}[p[0]]


def wins(code: str, hs: int, as_: int) -> bool | None:
    """Whether a market won on a final score (None: a whole line landed exactly, the stake back)."""
    p = parse(code)
    if not p:
        return None
    if p[0] == "W":
        return (hs > as_) == (p[1] == 1)
    if p[0] == "H":
        d = (hs - as_ if p[1] == 1 else as_ - hs) + p[2]
        return None if d == 0 else d > 0
    pts = hs + as_ if p[0] == "T" else (hs if p[1] == 1 else as_)
    t, over = (p[2], p[1]) if p[0] == "T" else (p[3], p[2])
    return None if pts == t else (pts > t) == over


# ── chances ──────────────────────────────────────────────────────────────────
def _pmf(mean: float, sd: float, lo: int, hi: int) -> dict[int, float]:
    out = {k: _N.cdf((k + 0.5 - mean) / sd) - _N.cdf((k - 0.5 - mean) / sd) for k in range(lo, hi + 1)}
    s = sum(out.values())
    return {k: v / s for k, v in out.items() if v > 1e-9}


def margins(mu: float, sd: float, lead: int = 0) -> dict[int, float]:
    """Final margins on whole points, none level: a tie goes to overtime, split evenly a few points either way."""
    m = _pmf(lead + mu, sd, int(lead + mu - 6 * sd) - 1, int(lead + mu + 6 * sd) + 1)
    tie = m.pop(0, 0.0)
    for k in (1, 2, 3, 4, 5, -1, -2, -3, -4, -5):
        m[k] = m.get(k, 0.0) + tie / 10
    return m


def totals(mean: float, sd: float, now: int = 0) -> dict[int, float]:
    return _pmf(now + mean, sd, max(now, int(now + mean - 6 * sd) - 1), int(now + mean + 6 * sd) + 1)


def chance(code: str, ln: dict, f: float = 1.0, score: tuple[int, int] = (0, 0)) -> tuple[float, float] | None:
    """(chance of winning, chance of the stake back) for a market, before the game (f = 1) or with a share f of it
    left at `score`; None when the line has no total and the market needs one."""
    p = parse(code)
    if not p:
        return None
    lead, now = score[0] - score[1], score[0] + score[1]
    if p[0] == "W" and f >= 1.0:
        q = ln["p_home"] if p[1] == 1 else 1 - ln["p_home"]
        return q, 0.0
    if p[0] in ("W", "H"):
        m = margins(ln["mu"] * f, SIGMA_M * math.sqrt(max(f, 1e-6)), lead)
        win = void = 0.0
        for k, q in m.items():
            w = (k > 0) == (p[1] == 1) if p[0] == "W" else wins(code, k, 0) if k >= 0 else wins(code, 0, -k)
            if w is None:
                void += q
            elif w:
                win += q
        return win, void
    if ln.get("t") is None:
        return None
    if p[0] == "T":
        dist, line_, over = totals(ln["t"] * f, SIGMA_T * math.sqrt(max(f, 1e-6)), now), p[2], p[1]
    else:
        mine = score[0] if p[1] == 1 else score[1]
        mean = (ln["t"] + (ln["mu"] if p[1] == 1 else -ln["mu"])) / 2
        dist, line_, over = totals(mean * f, SIGMA_TEAM * math.sqrt(max(f, 1e-6)), mine), p[3], p[2]
    win = sum(q for k, q in dist.items() if (k > line_) == over and k != line_)
    void = dist.get(int(line_), 0.0) if line_ == int(line_) else 0.0
    return win, void


def on_line(code: str, ln: dict) -> bool:
    """A market priced straight from ESPN's line (the winner, or the spread or total at ESPN's own number)."""
    p = parse(code)
    if not p:
        return False
    if p[0] == "W":
        return True
    if p[0] == "H" and ln.get("spread") is not None:
        return abs(p[2] - (ln["spread"] if p[1] == 1 else -ln["spread"])) < 0.01
    return p[0] == "T" and ln.get("total") is not None and abs(p[2] - ln["total"]) < 0.01


# ── the board ────────────────────────────────────────────────────────────────
def board(rows: list[dict], games: list[dict], now_ms: int, book_ms: int | None, book: str = "sportybet") -> list[dict]:
    """SportyBet's NBA prices matched to ESPN's games, each market with its chance and edge, in the shape the
    football board has (engine/betting.py), so the combo builder, Mixer and Vet take it as it is.
    games: [{id, home, away, t_ms, line, read_ms}] (the line read before tip-off)."""
    out = []
    age_h = (now_ms - book_ms) / B.HOUR if book_ms else 99.0
    for r in rows:
        if r["t_ms"] < now_ms + 10 * 60_000 or simulated(r):
            continue
        g = B.match_fixture(r["home"], r["away"], r["t_ms"], games, within_h=12)
        if not g or not g.get("line") or g["t_ms"] < now_ms + 10 * 60_000:
            continue
        ln = g["line"]
        for code, odds in (r.get("odds") or {}).items():
            got = chance(code, ln) if odds and odds > 1 else None
            if not got:
                continue
            p, pv = got
            if not 0 < p < 1:
                continue
            direct = on_line(code, ln)
            sel = (r.get("ids") or {}).get(code)
            out.append({"key": f"{g['id']}:{code}", "match_id": g["id"], "home": g["home"], "away": g["away"],
                        "league": "NBA", "league_name": "NBA", "t_ms": g["t_ms"], "market": code, "book": book,
                        "odds": odds, "odds_age_h": age_h, "fair_p": p, "p": p, "p_void": pv, "p_hist": p,
                        "fair_odds": (1 - pv) / p, "edge": odds * p + pv - 1, "edge_hist": odds * p + pv - 1,
                        "sharp_src": ln["src"] if direct else f"points model on {ln['src']}",
                        "model": None if direct else "points", "sharp_age_h": (now_ms - g["read_ms"]) / B.HOUR,
                        "pattern": None, "intl": False, "sel": sel,
                        "others": [{"book": book, "odds": odds, **({"sel": sel} if sel else {})}]})
    return out


def simulated(r: dict) -> bool:
    return any(SIMULATED.search(str(r.get(k) or "")) for k in ("home", "away", "league"))


def night_end(now_ms: int) -> int:
    """09:00 in Lagos after tonight's NBA games: the end of the rollover's day (from then, the next night's games)."""
    noon = ((now_ms + B.WAT) // B.DAY) * B.DAY - B.WAT + NIGHT_END_H * B.HOUR
    return noon if noon > now_ms else noon + B.DAY


def night_of(now_ms: int) -> str:
    """The night a moment belongs to, named by the US date of its games (09:00 to 09:00 in Lagos)."""
    from datetime import datetime, timezone
    return datetime.fromtimestamp((night_end(now_ms) - B.DAY - B.HOUR) / 1000, timezone.utc).strftime("%Y-%m-%d")


def rollover_ok(x: dict) -> bool:
    """The rollover's rules, as football's: odds 1.20 to 1.50, no worse than 2% under fair, not over 10% above it, fresh
    prices; on a game's winner, its total points over/under, or a team's points over/under (not the handicaps); and at
    least 70% to win."""
    return (ROLL_MIN <= x["odds"] <= ROLL_MAX and x["p"] >= ROLL_CHANCE and kind(x["market"]) in ROLL_KINDS and B.ROLL_EDGE <= x["edge"] <= B.EDGE_MAX
            and x["odds_age_h"] <= B.ODDS_FRESH_H and x["sharp_age_h"] <= B.SHARP_FRESH_H)


def roll_score(x: dict) -> float:
    """How likely a leg is, as the rollover ranks them: a line priced by the points model (every total at these odds)
    counts 2 points less than a winner priced straight from the moneyline."""
    return x["p"] - (ROLL_MODEL_CUT if x.get("model") else 0.0)


def rollover_pick(board_: list[dict], now_ms: int, after_ms: int | None = None) -> dict | None:
    """The next leg: of all tonight's games (to 09:00 in Lagos) tipping off after the last leg, the likeliest qualifying
    bet (roll_score), then the better edge. Not the earliest game, as football's: an NBA leg ends after nearly every
    other game has tipped off, so a night has one leg, and it should be the night's likeliest."""
    until = night_end(now_ms)
    c = [x for x in board_ if x["t_ms"] <= until and (after_ms is None or x["t_ms"] > after_ms) and rollover_ok(x)]
    return max(c, key=lambda x: (roll_score(x), x["edge"])) if c else None


def better_leg(open_: dict, board_: list[dict], now_ms: int, after_ms: int | None = None) -> dict | None:
    """Before the open leg tips off: tonight's likeliest leg if it's at least a point likelier (roll_score) than the
    open one as priced now (as booked if it's gone from the board), else None."""
    if open_["t_ms"] <= now_ms:
        return None
    best = rollover_pick(board_, now_ms, after_ms)
    if not best or best["key"] == open_["key"]:
        return None
    now = next((x for x in board_ if x["key"] == open_["key"]), open_)
    return best if roll_score(best) >= roll_score(now) + ROLL_SWAP else None


def value_bets(board_: list[dict]) -> list[dict]:
    """Flat value bets: odds 1.20 to 1.50, 2% to 10% over fair, on the markets priced straight from ESPN's line."""
    out = [x for x in board_ if FLAT_MIN <= x["odds"] <= FLAT_MAX and not x["model"] and FLAT_EDGE <= x["edge"] <= B.EDGE_MAX
           and x["odds_age_h"] <= B.ODDS_FRESH_H and x["sharp_age_h"] <= B.SHARP_FRESH_H]
    return sorted(out, key=lambda x: -x["edge"])


class Book(B.Book):
    """The NBA's paper book: football's, settled on basketball's markets."""

    def settle(self, results: list[dict], closing=None) -> list[dict]:
        done = []
        for b in [*self.flat, *self.picks]:
            if b["status"] != "open":
                continue
            if b.get("legs"):
                for g in b["legs"]:
                    if g["status"] == "open":
                        r = B.match_fixture(g["home"], g["away"], g["t_ms"], results, within_h=12)
                        if r and r.get("hg") is not None:
                            w = wins(g["market"], r["hg"], r["ag"])
                            g.update(status="void" if w is None else "won" if w else "lost", score=f"{r['hg']}-{r['ag']}")
                st = [g["status"] for g in b["legs"]]
                if "lost" in st or "open" not in st:
                    won = "lost" not in st
                    odds = math.prod(g["odds"] for g in b["legs"] if g["status"] == "won")
                    b.update(status="won" if won else "lost", score=f"{st.count('won')} of {len(st)}",
                             profit=round(b["stake"] * (odds - 1) if won else -b["stake"], 2), odds_paid=odds)
                    done.append(b)
                    if b in self.picks:
                        self._roll(b, won)
                continue
            r = B.match_fixture(b["home"], b["away"], b["t_ms"], results, within_h=12)
            if r and r.get("hg") is not None:
                w = wins(b["market"], r["hg"], r["ag"])
                if w is None:                                   # a whole line landed: the stake back
                    b.update(status="void", score=f"{r['hg']}-{r['ag']}", profit=0.0, odds_paid=1.0)
                else:
                    b.update(status="won" if w else "lost", score=f"{r['hg']}-{r['ag']}",
                             profit=round(b["stake"] * (b["odds"] - 1) if w else -b["stake"], 2))
                done.append(b)
                if b in self.picks and w is not None:             # a void leg leaves the chain as it was
                    self._roll(b, w)
        return done


# ── in-game ──────────────────────────────────────────────────────────────────
def clock(live: dict) -> tuple[float, float] | None:
    """(minutes played, game length) from SportyBet's clock: playedSeconds "29:31" and remainingTimeInPeriod "06:29" in
    period 3 → 12-minute quarters (NBA) or 10 (FIBA). None in overtime, at the end, or without a clock."""
    status = str(live.get("status") or "").strip().lower()
    if any(w in status for w in ("ot", "overtime", "ended", "not start", "interrupt", "abandon", "postpone")):
        return None

    def mins(s):
        mm, _, ss = str(s or "").strip().partition(":")
        try:
            return float(mm) + (float(ss) / 60 if ss else 0.0)
        except ValueError:
            return None
    try:
        period = int(str(live.get("period") or "0"))
    except ValueError:
        period = 0
    played, left = mins(live.get("played")), mins(live.get("remaining"))
    if period > 4:
        return None
    if played is None:
        return None
    qlen = 12.0
    if period >= 1 and left is not None and played + left > 0:
        qlen = 10.0 if abs((played + left) / period - 10.0) < 0.75 else 12.0
    if "half" in status or status in ("ht", "pause", "break"):
        return (2 * qlen if period <= 2 else played), 4 * qlen
    return min(played, 4 * qlen), 4 * qlen


def live_price(rows: list[dict], games: list[dict]) -> dict:
    """SportyBet's live NBA games priced: {"bets": [...] likeliest first, "games", "priced", "left_out": {why: n}}."""
    bets, left_out, priced, seen = [], {}, 0, {}
    rows = [r for r in rows if not simulated(r)]

    def skip(why):
        left_out[why] = left_out.get(why, 0) + 1

    for r in rows:
        live = r.get("live") or {}
        c = clock(live)
        score = _score(live.get("score"))
        if c is None or score is None:
            skip("overtime or no clock")
            continue
        played, length = c
        if length - played < LATE_LEFT_MIN:
            skip("last 3 minutes")
            continue
        g = B.match_fixture(r["home"], r["away"], r["t_ms"], games, within_h=6)
        if not g or not g.get("line"):
            skip("no pre-game line")
            continue
        ln, f = g["line"], (length - played) / length
        book = two_way_dec(r["odds"].get("BW1"), r["odds"].get("BW2"))
        model = chance("BW1", ln, f, score)[0]
        if not book:
            skip("no live winner price on SportyBet to check against")
            continue
        if abs(book[0] - model) > AGREE:
            skip("SportyBet's live prices disagree with the model (an injury or foul trouble?)")
            continue
        priced += 1
        for code, odds in r["odds"].items():
            got = chance(code, ln, f, score)
            if not got:
                continue
            win, void = got
            edge = odds * win + void - 1
            key = f"{r.get('event') or g['id']}:{code}"
            seen[key] = {"odds": odds, "edge": edge, "p": win + void, "p_win": win, "p_void": void,     # still offered
                         "fair_odds": (1 - void) / win if win else None, "minute": round(played), "quarter": live.get("status"),
                         "score": list(score)}
            if odds < LIVE_ODDS_MIN or win >= 0.995 or win + void < LIVE_CHANCE:
                continue
            if not B.ROLL_EDGE <= edge <= B.EDGE_MAX:
                continue
            bets.append({"key": key, "home": g["home"], "away": g["away"], "league": "NBA",
                         "market": code, "odds": odds, "p": win + void, "p_win": win, "p_void": void, "edge": edge,
                         "fair_odds": (1 - void) / win if win else None, "minute": round(played), "length": length,
                         "quarter": live.get("status"), "score": list(score), "sel": (r.get("ids") or {}).get(code)})
    bets.sort(key=lambda x: (-x["p"], -x["edge"]))
    return {"bets": bets, "games": len(rows), "priced": priced, "left_out": left_out, "seen": seen}


def two_way_dec(a, b) -> tuple[float, float] | None:
    if not a or not b or a <= 1 or b <= 1:
        return None
    ia, ib = 1 / a, 1 / b
    return ia / (ia + ib), ib / (ia + ib)


def _score(s) -> tuple[int, int] | None:
    parts = str(s or "").replace("-", ":").split(":")
    try:
        return int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        return None
