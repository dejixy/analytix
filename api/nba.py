"""
The NBA bets page (/nba): football's rollover, value bets, combo builder (slip, Mixer bundle, Vet) and in-game section,
on SportyBet's NBA prices, with fair chances from ESPN's pre-game lines (engine/hoops.py). Its own paper book
(data/bets_nba.json): the football book and its rollover are separate.

    ESPN's NBA scoreboard   free: every game's moneyline, spread and total before tip-off, then the score and the
                            result. Read every 15 minutes, every 3 while a game is on or about to start.
    SportyBet               sent from the laptop: the pre-game prices with every read of the books, the live games
                            every 30 seconds (scripts/naijaOdds.py)

SportyBet booking codes and Vet tickets go through the football page's queue (the laptop serves both).
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from api.public import scrub
from engine import betting as B
from engine import combos as C
from engine import hoops as H
from engine import vet as V

log = logging.getLogger("analytix.nba")
PASS_S = 600                     # booking, settling: every 10 minutes
ESPN_S, ESPN_BUSY_S = 900, 180
OFFER_FRESH_S = 60 * 60          # SportyBet's last read counts for "still offered" this long
LAPTOP_ESPN_S = 45 * 60          # ESPN's scoreboards as the laptop sent them count as current this long
CHASE_AFTER_H, CHASE_EVERY_S = 3, 900   # a bet still open 3 hours after tip-off: its game asked for by id, every 15 min
LIVE_FRESH_S = 120
KEEP_DAYS = 4


class NbaService:
    def __init__(self, runtime, path=None):
        self.rt = runtime
        self.book = H.Book(path)
        self.games: dict[str, dict] = {}                       # ESPN's games: {id: {home, away, t_ms, line, read_ms, ...}}
        self.odds: dict = {"t_ms": None, "rows": []}            # SportyBet's NBA prices, as the laptop last sent them
        self.live_rows: list[dict] = []
        self.live_at = 0.0
        self.status = {"espn": {"ok": False, "at": None, "error": None}}
        self.fetch_scoreboard = None
        self.fetch_game = None
        self._chased: dict[str, int] = {}                      # ESPN id -> when its game was last asked for by id
        self._laptop_ms = 0                                    # when the laptop last sent ESPN's scoreboards
        self._v = 0
        self._board: tuple | None = None
        self._combos: tuple | None = None
        self._live_view: tuple | None = None
        self._live_shown: dict = {}
        self._tasks: list[asyncio.Task] = []

    # ── lifecycle ──────────────────────────────────────────────────────────
    async def start(self) -> None:
        if self.rt.mode == "live":
            self._tasks = [asyncio.create_task(self._espn_loop(), name="nba-espn"),
                           asyncio.create_task(self._pass_loop(), name="nba-pass")]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self.book.save()

    async def _espn_loop(self) -> None:
        await asyncio.sleep(30)
        while True:
            wait = ESPN_S
            try:
                await self.read_espn()
                await self.chase()
                wait = ESPN_BUSY_S if self._busy() else ESPN_S
            except Exception as exc:                          # noqa: BLE001 - the loop never stops: the next read tries again
                log.warning("nba ESPN: %s", scrub(exc))
            await asyncio.sleep(wait)

    async def _pass_loop(self) -> None:
        await asyncio.sleep(90)
        while True:
            try:
                self.pass_(int(time.time() * 1000))
            except Exception as exc:                          # noqa: BLE001 - the next pass tries again
                log.warning("nba pass: %s", scrub(exc))
            await asyncio.sleep(PASS_S)

    def _busy(self, now_ms: int | None = None) -> bool:
        now = now_ms or int(time.time() * 1000)
        return any(g.get("state") == "in" or 0 < g["t_ms"] - now < 30 * 60_000
                   or (g["t_ms"] < now and not g.get("completed") and now - g["t_ms"] < 4 * B.HOUR) for g in self.games.values())

    # ── ESPN ───────────────────────────────────────────────────────────────
    def _open_games(self) -> list[dict]:
        """Every game an open paper bet waits on (a slip's open legs one by one)."""
        out = []
        for b in [*self.book.flat, *self.book.picks]:
            if b["status"] == "open":
                out += [g for g in b["legs"] if g["status"] == "open"] if b.get("legs") else [b]
        return out

    def espn_days(self, now_ms: int | None = None) -> list[str]:
        """The US days to read: yesterday, today and tomorrow, and the day of any game an open bet waits on."""
        now = now_ms or int(time.time() * 1000)
        us = datetime.fromtimestamp(now / 1000, timezone.utc) - timedelta(hours=5)
        days = [(us + timedelta(days=k)).strftime("%Y%m%d") for k in (-1, 0, 1)]
        for b in self._open_games():
            d = (datetime.fromtimestamp(b["t_ms"] / 1000, timezone.utc) - timedelta(hours=5)).strftime("%Y%m%d")
            if b["t_ms"] > now - KEEP_DAYS * B.DAY and d not in days:
                days.append(d)
        return days

    def take_espn(self, raw: dict, now_ms: int) -> int:
        """ESPN's NBA scoreboards as the laptop read them ({US day: scoreboard}): ESPN turns the server away, so the
        laptop reads them with SportyBet's prices. Lines before tip-off, then scores and results, as the server's own."""
        from ingestion import intel as I
        n = 0
        for d, js in list(raw.items())[:8]:
            for g in I.parse_scoreboard(js if isinstance(js, dict) else {}, "basketball", "nba"):
                try:
                    self.take(g, now_ms)
                    n += 1
                except Exception as exc:                      # noqa: BLE001 - one odd game doesn't lose the rest
                    log.info("nba ESPN game %s from the laptop: %s", g.get("id"), scrub(exc))
        if n:
            self._laptop_ms = now_ms
            self.status["espn"] = {"ok": True, "at": now_ms, "error": None}
        return n

    async def read_espn(self) -> None:
        """Yesterday's, today's and tomorrow's NBA games (US dates), and the day of any game an open bet waits on: lines
        before tip-off, then scores and results. Each day, and each game in it, on its own: one that fails doesn't keep
        the others out."""
        from ingestion import intel as I
        fetch = self.fetch_scoreboard or I.fetch_scoreboard
        now = int(time.time() * 1000)
        read, errors = 0, []
        for d in self.espn_days(now):
            try:
                games = await fetch("basketball", "nba", d)
            except Exception as exc:                          # noqa: BLE001 - shown on the page; the next read tries again
                errors.append(f"{d}: {scrub(exc)[:160]}")
                continue
            read += 1
            for g in games or []:
                try:
                    self.take(g, now)
                except Exception as exc:                      # noqa: BLE001 - one odd game doesn't lose the rest
                    log.info("nba ESPN game %s: %s", g.get("id"), scrub(exc))
        if errors:
            log.info("nba ESPN scoreboards: %s", "; ".join(errors))
        if read or now - self._laptop_ms > LAPTOP_ESPN_S * 1000:       # the laptop's recent read stands for a failed one
            self.status["espn"] = {"ok": read > 0, "at": now if read else self.status["espn"]["at"],
                                   "error": "; ".join(errors)[:200] or None}
        for k in [k for k, g in self.games.items() if g["t_ms"] < now - KEEP_DAYS * B.DAY]:
            del self.games[k]
        self._v += 1

    async def chase(self, now_ms: int | None = None) -> None:
        """A game an open bet waits on, 3 hours past tip-off and still not final on the scoreboards: asked for by its own
        ESPN id (the game's page), every 15 minutes until it is."""
        from ingestion import intel as I
        fetch = self.fetch_game or I.fetch_game
        now = now_ms or int(time.time() * 1000)
        done = self.results()
        for b in self._open_games():
            espn = str(b.get("match_id") or b.get("key") or "").split(":")
            espn = espn[1] if len(espn) > 1 and espn[0] == "nba" else ""
            if (not espn or not now - KEEP_DAYS * B.DAY < b["t_ms"] < now - CHASE_AFTER_H * B.HOUR
                    or now - self._chased.get(espn, 0) < CHASE_EVERY_S * 1000
                    or B.match_fixture(b["home"], b["away"], b["t_ms"], done, within_h=12)):
                continue
            self._chased[espn] = now
            try:
                g = await fetch("basketball", "nba", espn)
            except Exception as exc:                          # noqa: BLE001 - asked again in 15 minutes
                log.info("nba ESPN game %s by id: %s", espn, scrub(exc))
                continue
            if g:
                self.take(g, now)
                log.info("nba ESPN game %s by id: %s %s-%s %s", espn, g.get("state"), g.get("home_score"), g.get("away_score"),
                         "final" if g.get("completed") else "not final")
        self._chased = {k: t for k, t in self._chased.items() if now - t < B.DAY}

    def take(self, g: dict, now_ms: int) -> None:
        """One ESPN game in: its line is kept from before tip-off (a read during the game would be ESPN's live line)."""
        if not g.get("start_ms"):
            return
        home, away = (g.get("home") or {}).get("team") or {}, (g.get("away") or {}).get("team") or {}
        old = self.games.get(g["id"], {})
        ln = H.line(g.get("odds") or {}) if g.get("state") == "pre" and now_ms < g["start_ms"] else None
        self.games[g["id"]] = {
            "id": f"nba:{g['id']}", "espn": g["id"], "home": home.get("displayName") or "", "away": away.get("displayName") or "",
            "t_ms": g["start_ms"], "state": g.get("state"), "completed": bool(g.get("completed")),
            "hg": g.get("home_score"), "ag": g.get("away_score"), "detail": g.get("detail"),
            "line": ln or old.get("line"), "read_ms": now_ms if ln else old.get("read_ms")}

    def lined(self) -> list[dict]:
        return [g for g in self.games.values() if g.get("line")]

    def results(self) -> list[dict]:
        return [{"home": g["home"], "away": g["away"], "t_ms": g["t_ms"], "hg": g["hg"], "ag": g["ag"]}
                for g in self.games.values() if g.get("completed") and g.get("hg") is not None]

    # ── SportyBet, from the laptop ─────────────────────────────────────────
    def push(self, payload: dict, token: str = "", public: bool = False) -> dict:
        """The laptop's SportyBet NBA prices and ESPN's NBA scoreboards, sent with every read of the books ("rows" null:
        SportyBet wasn't read, its last prices stay). The reply tells the laptop which days to read from ESPN next time.
        A result in what came is settled now, not on the next pass."""
        self.rt.bets._check(token, public)
        now = int(time.time() * 1000)
        if payload.get("rows") is not None:
            self.odds = {"t_ms": now, "rows": parse(payload)}
        espn = self.take_espn(payload["espn"], now) if isinstance(payload.get("espn"), dict) else 0
        self._v += 1
        if espn and self._open_games():
            try:
                self.pass_(now)
            except Exception as exc:                          # noqa: BLE001 - the 10-minute pass tries again
                log.warning("nba pass: %s", scrub(exc))
        return {"games": len(self.odds["rows"]), "espn": espn, "espn_days": self.espn_days(now),
                "matched": sum(1 for r in self.odds["rows"] if B.match_fixture(r["home"], r["away"], r["t_ms"], self.lined(), within_h=12))}

    def live_push(self, payload: dict, token: str = "", public: bool = False) -> dict:
        """Every 30 seconds: SportyBet's NBA games being played."""
        self.rt.bets._check(token, public)
        self.live_rows, self.live_at = parse(payload, live=True), time.time()
        return {"games": len(self.live_rows)}

    # ── the board, the rollover, the value bets ───────────────────────────
    def board(self, now_ms: int | None = None) -> list[dict]:
        now = now_ms or int(time.time() * 1000)
        key = (self._v, now // 60_000)
        if not self._board or self._board[0] != key:
            self._board = (key, H.board(self.odds["rows"], self.lined(), now, self.odds["t_ms"]))
        return self._board[1]

    def pass_(self, now_ms: int) -> None:
        """Settle what's finished, book the value bets, and the rollover's next leg once the last has settled. Before the
        open leg tips off: withdrawn if it's under the 70% floor or SportyBet no longer offers its line (the night's
        likeliest qualifying leg is booked instead), swapped if tonight has one a point likelier."""
        for b in self.book.settle(self.results()):
            log.info("nba settled %s v %s %s: %s %s", b["home"], b["away"], b["market"], b["status"], b.get("score"))
        board = self.board(now_ms)
        for x in H.value_bets(board):
            self.book.add_flat(x, now_ms)
        open_ = self.book.open_pick()
        if open_:                                             # under 70% as priced now, or its line gone: withdrawn before tip-off
            cur = next((x for x in board if x["key"] == open_["key"]), open_)
            why = (f"{cur['p']:.1%}, under the {H.ROLL_CHANCE:.0%} floor" if cur["p"] < H.ROLL_CHANCE
                   else "its line is no longer on SportyBet" if self._not_offered(open_, now_ms) else None)
            if why and self.book.replace_open(now_ms, lambda p: False):
                log.info("nba rollover: %s v %s %s withdrawn (%s)", open_["home"], open_["away"], open_["market"], why)
                open_ = None
        if open_:                                             # a likelier leg tonight: the open one is swapped before tip-off
            before = next((p for p in reversed(self.book.picks) if p is not open_ and p["status"] not in ("replaced", "open")), None)
            better = H.better_leg(open_, board, now_ms, before["t_ms"] if before else None)
            if better and self.book.replace_open(now_ms, lambda p: False):
                log.info("nba rollover: %s v %s %s swapped for %s v %s %s (likelier)", open_["home"], open_["away"],
                         open_["market"], better["home"], better["away"], better["market"])
                self.book.add_pick(better, H.night_of(now_ms), now_ms)
        elif self.book.chain["refills"] <= B.ROLL_REFILLS:
            last = self.book.last_pick()
            pick = H.rollover_pick(board, now_ms, last["t_ms"] if last else None)
            if pick:
                self.book.add_pick(pick, H.night_of(now_ms), now_ms)
        self.book.save()

    def _not_offered(self, leg: dict, now_ms: int) -> bool:
        """SportyBet's last read (under an hour old) has the leg's game but no longer its line: it can't be placed. Not when
        the read is older (the laptop is off) or the game has left the list."""
        if not self.odds["t_ms"] or now_ms - self.odds["t_ms"] > OFFER_FRESH_S * 1000:
            return False
        g = B.match_fixture(leg["home"], leg["away"], leg["t_ms"], self.odds["rows"], within_h=3)
        return bool(g) and leg["market"] not in g["odds"]

    def _roll_view(self, now: int, public: bool) -> dict:
        night = H.night_of(now)
        todays = [p for p in self.book.picks if p["day"] == night and p["status"] != "replaced"]
        open_pick = self.book.open_pick()
        candidate = None
        if not open_pick and self.book.chain["refills"] <= B.ROLL_REFILLS:
            last = self.book.last_pick()
            candidate = H.rollover_pick(self.board(now), now, last["t_ms"] if last else None)
        today = open_pick or (todays[-1] if todays and not candidate else None)
        chain = self.book.chain
        p_now = (today or candidate or {}).get("p")
        left = B.ROLL_TARGET - chain["day"]
        return {"today": today, "candidate": candidate, "chain": chain, "target": B.ROLL_TARGET, "range": [H.ROLL_MIN, H.ROLL_MAX],
                "today_legs": len(todays), "today_won": sum(1 for p in todays if p["status"] == "won"), "misses": [],
                "slip": False, "refills_max": B.ROLL_REFILLS, "start": B.ROLL_START,
                "p_finish": B.chain_odds(p_now, left) if p_now else None, "days_left": left,
                "history": [] if public else self.book.picks[-30:][::-1]}

    def snapshot(self, public: bool = False) -> dict:
        now = int(time.time() * 1000)
        board = self.board(now)
        until = H.night_end(now)
        tonight = [g for g in self.games.values() if now - 3 * B.HOUR < g["t_ms"] <= until]
        return {"now_ms": now, "enabled": self.rt.mode == "live", "public": public,
                "rollover": self._roll_view(now, public),
                "value": [{**x, "rule": "new"} for x in H.value_bets(board)[:60]],
                "near": [{**x, "rule": "new" if x["edge"] >= H.FLAT_EDGE else None} for x in board
                         if H.FLAT_MIN <= x["odds"] <= H.FLAT_MAX and not x["model"]][:40],
                "record": self.book.record(), "flat_recent": [] if public else self.book.flat[-40:][::-1],
                "settings": {"flat": [H.FLAT_MIN, H.FLAT_MAX, H.FLAT_EDGE, B.FLAT_STAKE], "flat_low": H.FLAT_EDGE,
                             "edge_max": B.EDGE_MAX, "lower": [], "goals": [], "roll": [H.ROLL_MIN, H.ROLL_MAX, B.ROLL_EDGE]},
                "tonight": len(tonight), "lined": sum(1 for g in tonight if g.get("line")),
                "sources": {"espn": self.status["espn"], "sportybet": {"t_ms": self.odds["t_ms"], "games": len(self.odds["rows"])},
                            "board": len(board)}}

    # ── the combo builder, Mixer bundle, Vet ──────────────────────────────
    def _solvers(self, days: int, kinds: tuple | None) -> tuple[dict, int]:
        now = int(time.time() * 1000)
        board = self.board(now)
        if not self._combos or self._combos[0] is not board:
            self._combos = (board, {})
        kept = self._combos[1]
        kinds = tuple(k for k in H.KINDS if k in (kinds or H.KINDS)) or H.KINDS
        days = days if days in C.DAYS else 1
        if (days, kinds) not in kept:
            until = H.night_end(now) if days == 0 else now + days * B.DAY
            bets = [x for x in board if H.kind(x["market"]) in kinds]
            kept[(days, kinds)] = {"sportybet": C.Builder(C.legs(bets, "sportybet", self.odds["t_ms"], now, until))}
        return kept[(days, kinds)], now

    async def combo(self, target: float, days: int = 1, least: float | None = None, kinds: tuple | None = None,
                    games: int | None = None) -> dict:
        sv, now = self._solvers(days, kinds)
        games = games if games in C.GAME_CAPS else None
        out = await asyncio.to_thread(C.build, sv, target, None, least, None, None, games)
        return {**out, "days": days, "kinds": list(kinds or H.KINDS), "models": {}, "now_ms": now, "leagues": [], "picked": []}

    async def bundle(self, target: float, days: int = 1, least: float | None = None, kinds: tuple | None = None,
                     games: int | None = None, n: int = 5) -> dict:
        sv, now = self._solvers(days, kinds)
        games = games if games in C.GAME_CAPS else None
        out = await asyncio.to_thread(C.bundle, sv, target, n, least, None, games)
        return {**out, "days": days, "now_ms": now, "bets": sum(x.n for x in sv.values()), "books": ["sportybet"], "book": None}

    async def combo_code(self, target: float, days: int = 1, least: float | None = None, kinds: tuple | None = None,
                         which: str = "slip", games: int | None = None, tickets: int = 5, public: bool = False) -> dict:
        if which.startswith("t") and which[1:].isdigit():
            got = await self.bundle(target, days, least, kinds, games, tickets)
            k = int(which[1:])
            s = got["tickets"][k - 1] if 1 <= k <= len(got["tickets"]) else None
        else:
            s = (await self.combo(target, days, least, kinds, games))["slip"]
        out = self.rt.bets._code_job(s)
        return out if not public else {**out, "why": "no code right now: try again in a minute" if out.get("why") else None}

    async def vet(self, code: str, kinds: tuple | None = None, public: bool = False) -> dict:
        """A SportyBet ticket of NBA games, loaded through the football page's queue, checked against the NBA board."""
        got = await self.rt.bets.vet(code, None, None, public)
        if got.get("status") != "ready":
            return got
        sv, now = self._solvers(1, kinds)
        legs = self.rt.bets.vets[got["code"]]["legs"]
        res = await asyncio.to_thread(V.vet, legs, self.board(now), sv["sportybet"].bets, now)
        return {"status": "ready", "code": got["code"], **res, "loaded_ms": got.get("loaded_ms"),
                "deadline_ms": got.get("deadline_ms"), "fresh": bool(self.odds["t_ms"]) and now - self.odds["t_ms"] <= 2 * B.HOUR}

    async def vet_code(self, code: str, kinds: tuple | None = None, public: bool = False) -> dict:
        got = await self.vet(code, kinds, public)
        if got.get("status") != "ready":
            return {"status": "none", "why": "the ticket isn't loaded yet"}
        v = got["vetted"]
        s = {"book": "sportybet", "legs": v["legs"], "odds": v["odds"], "last_ms": max(x["t_ms"] for x in v["legs"])} if v["legs"] else None
        out = self.rt.bets._code_job(s)
        return out if not public else {**out, "why": "no code right now: try again in a minute" if out.get("why") else None}

    # ── Recommended (the Value bets box) ───────────────────────────────────
    async def recommend(self, target: float) -> dict:
        """The best single NBA value bet near the odds and the likeliest slip of them (the next 24 hours; on ESPN's own
        lines, 2%+ over fair)."""
        now = int(time.time() * 1000)
        board = self.board(now)
        if not self._combos or self._combos[0] is not board:
            self._combos = (board, {})
        kept = self._combos[1]
        key = ("recommend", round(float(target), 2))
        if key not in kept:
            pool = C.value_pool(board, "sportybet", self.odds["t_ms"], now, now + B.DAY, lambda x: H.FLAT_EDGE)
            kept[key] = await asyncio.to_thread(C.recommend, pool, target)
        return {**kept[key], "now_ms": now}

    async def recommend_code(self, target: float, which: str = "slip", public: bool = False) -> dict:
        got = await self.recommend(target)
        x = got["single"]
        s = got["slip"] if which == "slip" else {"book": "sportybet", "legs": [x], "odds": x["odds"], "last_ms": x["t_ms"]} if x else None
        out = self.rt.bets._code_job(s)
        return out if not public else {**out, "why": "no code right now: try again in a minute" if out.get("why") else None}

    # ── in-game ────────────────────────────────────────────────────────────
    async def live(self) -> dict:
        now = time.time()
        out = {"fresh": now - self.live_at <= LIVE_FRESH_S, "at_ms": int(self.live_at * 1000) if self.live_at else None,
               "chance": H.LIVE_CHANCE, "odds_min": H.LIVE_ODDS_MIN, "edge": [B.ROLL_EDGE, B.ROLL_EDGE, B.EDGE_MAX],
               "now_ms": int(now * 1000)}
        if not out["fresh"]:
            return {**out, "bets": [], "games": 0, "priced": 0, "left_out": {}}
        key = (self.live_at, self._v)
        if not self._live_view or self._live_view[0] != key:
            from engine import live as L
            got = await asyncio.to_thread(H.live_price, self.live_rows, self.lined())
            got["bets"] = L.hold(self._live_shown, got, int(self.live_at * 1000))
            got.pop("seen", None)
            self._live_view = (key, got)
        return {**out, **self._live_view[1]}


def parse(payload: dict, live: bool = False) -> list[dict]:
    """The laptop's NBA rows: {home, away, t_ms, odds: {code: price}, ids: {code: SportyBet's ids}, live, event}."""
    out = []
    for r in (payload.get("rows") or [])[:200]:
        try:
            odds = {k: float(v) for k, v in (r.get("odds") or {}).items() if H.CODE.match(str(k)) and v and float(v) > 1}
            if not (r.get("home") and r.get("away") and odds) or (live and not isinstance(r.get("live"), dict)):
                continue
            row = {"home": str(r["home"])[:60], "away": str(r["away"])[:60], "t_ms": int(r["t_ms"]), "league": str(r.get("league") or "")[:60],
                   "odds": odds}
            ids = {k: {f: str(v.get(f) or "")[:60] for f in ("event", "market", "specifier", "outcome")}
                   for k, v in (r.get("ids") or {}).items() if k in odds and isinstance(v, dict) and v.get("event")}
            if ids:
                row["ids"] = ids
                row["event"] = next(iter(ids.values()))["event"]
            if live:
                row["live"] = {k: str(r["live"].get(k) or "")[:24] for k in ("score", "played", "remaining", "status", "period")}
            out.append(row)
        except (TypeError, ValueError, KeyError):
            continue
    return out
