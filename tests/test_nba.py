"""The NBA bets page: ESPN's lines, the points model, the board, the rollover, in-game, the collector and the service."""
import asyncio
import importlib.util
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import betting as B
from engine import hoops as H

HR = B.HOUR
ODDS = {"home_ml": -160, "away_ml": 135, "provider": "ESPN BET", "spread": -3.5, "spread_home_odds": -110,
        "spread_away_odds": -110, "total": 237.5, "over_odds": -112, "under_odds": -108}


def _collector():
    spec = importlib.util.spec_from_file_location("naijaOdds", Path(__file__).parent.parent / "scripts" / "naijaOdds.py")
    N = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(N)
    return N


def test_espn_lines_become_the_models_numbers():
    from ingestion import intel as I
    ev = {"id": "9", "date": "2026-12-02T00:00Z", "competitions": [{
        "competitors": [{"homeAway": "home", "team": {"displayName": "Cleveland Cavaliers"}, "score": "0"},
                        {"homeAway": "away", "team": {"displayName": "Indiana Pacers"}, "score": "0"}],
        "status": {"type": {"state": "pre"}},
        "odds": [{"provider": {"name": "ESPN BET"}, "details": "CLE -3.5",
                  "moneyline": {"home": {"close": {"odds": "-160"}}, "away": {"close": {"odds": "+135"}}},
                  "pointSpread": {"home": {"close": {"line": "-3.5", "odds": "-110"}}, "away": {"close": {"line": "+3.5", "odds": "-110"}}},
                  "total": {"over": {"close": {"line": "o237.5", "odds": "-112"}}, "under": {"close": {"line": "u237.5", "odds": "-108"}}}}]}]}
    g = I.parse_event(ev, "basketball", "nba")
    assert {k: g["odds"][k] for k in ("spread", "total", "over_odds", "spread_home_odds")} == \
        {"spread": -3.5, "total": 237.5, "over_odds": -112, "spread_home_odds": -110}
    ln = H.line(g["odds"])
    assert abs(ln["p_home"] - 0.5912) < 1e-3 and abs(ln["mu"] - 3.5) < 1e-9 and 237.5 < ln["t"] < 238
    flipped = H.line({**ODDS, "spread": 3.5})                               # a wrong sign is put right by the moneyline
    assert flipped["spread"] == -3.5 and H.line({"home_ml": None}) is None


def test_points_model_prices_every_line():
    ln = H.line(ODDS)
    w1, w2 = H.chance("BW1", ln)[0], H.chance("BW2", ln)[0]
    assert abs(w1 + w2 - 1) < 1e-12 and abs(w1 - ln["p_home"]) < 1e-12
    for h in (-7.5, -3.5, 1.5, 6.5):                                        # a handicap and its other side add to 1
        a, b = H.chance(H.code_hcp(1, h), ln), H.chance(H.code_hcp(2, -h), ln)
        assert abs(a[0] + b[0] - 1) < 1e-6 and a[1] == b[1] == 0
    whole = H.chance("BH1M40", ln)
    assert whole[1] > 0 and abs(whole[0] + whole[1] + H.chance("BH2P40", ln)[0] - 1) < 1e-6
    assert H.chance("BO2255", ln)[0] > H.chance("BO2375", ln)[0] > H.chance("BO2455", ln)[0]
    assert abs(H.chance("BO2375", ln)[0] + H.chance("BU2375", ln)[0] - 1) < 1e-6
    assert H.chance("BT1O1185", ln)[0] > H.chance("BT2O1185", ln)[0]       # the favourite scores more
    assert H.on_line("BH1M35", ln) and H.on_line("BH2P35", ln) and H.on_line("BO2375", ln) and not H.on_line("BH1P15", ln)
    late = H.chance("BW1", ln, 0.05, (100, 90))[0]                          # 10 up, 2.4 minutes left
    assert late > 0.95 and H.chance("BW1", ln, 0.05, (90, 100))[0] < 0.05
    assert H.wins("BH1M35", 104, 100) and H.wins("BH1M40", 104, 100) is None and not H.wins("BU2375", 120, 118)
    assert H.wins("BT2O1155", 100, 116) and H.parse("BT1O1185") == ("TT", 1, True, 118.5) and H.kind("BH2P35") == "spread"
    assert H.parse("O25") is None and H.parse("BTTS") is None


def _games(now):
    return [{"id": "nba:1", "home": "Cleveland Cavaliers", "away": "Indiana Pacers", "t_ms": now + 14 * HR, "line": H.line(ODDS),
             "read_ms": now - HR},
            {"id": "nba:2", "home": "Boston Celtics", "away": "Utah Jazz", "t_ms": now + 15 * HR,
             "line": H.line({**ODDS, "home_ml": -500, "away_ml": 380, "spread": -11.5}), "read_ms": now - HR}]


def _rows(now, games):
    rows = []
    for g in games:
        odds = {}
        for code in ("BW1", "BW2", "BH1M35", "BH2P35", "BH1P15", "BO2375", "BU2375", "BH2P115", "BH1M115"):
            p, pv = H.chance(code, g["line"])
            odds[code] = round((1 - pv) / p * 0.97, 2)
        rows.append({"home": g["home"], "away": g["away"], "t_ms": g["t_ms"], "odds": odds,
                     "ids": {k: {"event": g["id"], "market": "219", "specifier": "", "outcome": k} for k in odds}})
    rows[1]["odds"]["BW1"] = round(1 / H.chance("BW1", games[1]["line"])[0] * 1.0, 2)       # the Celtics at fair
    rows.append({**rows[0], "home": "Sharks", "away": "Tigers"})                              # no ESPN game: left off
    return rows


def test_board_rollover_and_value_bets(monkeypatch):
    now = int(time.time() * 1000)
    real_end = H.night_end
    monkeypatch.setattr(H, "night_end", lambda now_ms: now_ms + 20 * HR)                     # whatever the time of day
    games = _games(now)
    board = H.board(_rows(now, games), games, now, now)
    assert {x["home"] for x in board} == {"Cleveland Cavaliers", "Boston Celtics"}
    x = next(x for x in board if x["home"] == "Boston Celtics" and x["market"] == "BW1")
    assert x["model"] is None and abs(x["edge"] - (x["odds"] * x["p"] - 1)) < 1e-12 and x["others"][0]["sel"]["event"] == "nba:2"
    assert next(x for x in board if x["market"] == "BH1P15")["model"] == "points"
    pick = H.rollover_pick(board, now)
    assert pick["home"] == "Boston Celtics" and pick["market"] == "BW1" and H.rollover_ok(pick)
    win = pick["p"]                                       # a total a point likelier than the Celtics loses (model: -2)...
    ln = games[0]["line"]
    lines = {code: H.chance(code, ln)[0] for code in (H.code_total(True, t + 0.5) for t in range(200, 240))}
    near = min((c for c, p in lines.items() if win < p < win + 0.02 and H.ROLL_MIN <= 1 / p), key=lambda c: abs(lines[c] - win - 0.01))
    far = min((c for c, p in lines.items() if win + 0.025 < p and H.ROLL_MIN <= 1 / p), key=lambda c: lines[c])
    extra = lambda code: H.board([{**_rows(now, games)[0], "odds": {code: round(1 / lines[code], 2)},
                                   "ids": {code: {"event": "nba:1", "market": "225", "specifier": "", "outcome": "12"}}}], games, now, now)
    b2 = board + extra(near)
    assert H.rollover_pick(b2, now)["market"] == "BW1"
    b3 = board + extra(far)                                # ...one 2.5+ points likelier wins
    got = H.rollover_pick(b3, now)
    assert got["market"] == far and got["model"] == "points" and H.roll_score(got) == got["p"] - H.ROLL_MODEL_CUT
    assert not H.rollover_ok({**pick, "market": "BH1M35"})                                   # never a handicap
    assert H.rollover_pick(board, now, after_ms=games[1]["t_ms"]) is None                    # after the last leg: none left
    assert all(not v["model"] and v["edge"] >= H.FLAT_EDGE for v in H.value_bets(board))
    assert real_end(now) > now and real_end(now) - now <= B.DAY
    assert time.gmtime(real_end(now) / 1000).tm_hour == H.NIGHT_END_H - 1                     # 09:00 in Lagos
    from engine import combos as C
    sv = {"sportybet": C.Builder(C.legs(board, "sportybet", now, now, now + 2 * B.DAY))}
    assert C.build(sv, 1.3)["slip"] and C.bundle(sv, 1.3, 2)["tickets"]


def test_the_nba_book_settles_basketball_markets(tmp_path):
    now = int(time.time() * 1000)
    book = H.Book(tmp_path / "nba.json")
    bet = {"key": "k1", "match_id": "nba:1", "home": "Cleveland Cavaliers", "away": "Indiana Pacers", "t_ms": now - 3 * HR,
           "market": "BH1M40", "book": "sportybet", "odds": 1.9, "p": 0.5, "edge": -0.05}
    book.add_flat(bet, now)
    book.add_flat({**bet, "key": "k2", "market": "BW2"}, now)
    p = book.add_pick({**bet, "key": "k3", "market": "BW1", "odds": 1.3}, "2026-12-01", now)
    done = book.settle([{"home": "Cleveland Cavaliers", "away": "Indiana Pacers", "t_ms": now - 3 * HR, "hg": 104, "ag": 100}])
    assert [b["status"] for b in done] == ["void", "lost", "won"] and p["status"] == "won"
    assert book.chain["balance"] == 5000 * 1.3 and book.flat[0]["profit"] == 0 and book.record()["flat"]["won"] == 0


def test_in_game_reads_the_clock_and_prices_live_bets():
    assert H.clock({"played": "29:31", "remaining": "06:29", "status": "Q3", "period": "3"}) == (29 + 31 / 60, 48.0)
    assert H.clock({"played": "17:54", "remaining": "02:06", "status": "Q2", "period": "2"}) == (17.9, 40.0)    # FIBA
    assert H.clock({"played": "24:00", "remaining": "00:00", "status": "Halftime", "period": "2"})[0] == 24.0
    assert H.clock({"played": "50:00", "status": "OT", "period": "5"}) is None and H.clock({"status": "Q1"}) is None
    now = int(time.time() * 1000)
    games = [{**g, "t_ms": now - HR} for g in _games(now)]
    ln = games[0]["line"]
    f = (48 - 30) / 48
    w = H.chance("BW1", ln, f, (70, 66))[0]
    odds = {"BW1": round(0.96 / w, 2), "BW2": round(0.96 / (1 - w), 2)}
    for code in ("BH1P15", "BO2375", "BU2375", "BH2P35"):
        p, pv = H.chance(code, ln, f, (70, 66))
        odds[code] = round((1 - pv) / p, 2)
    live = {"score": "70:66", "played": "30:00", "remaining": "06:00", "status": "Q3", "period": "3"}
    row = {"home": "Cleveland Cavaliers", "away": "Indiana Pacers", "t_ms": now - HR, "odds": odds, "live": live, "event": "e1"}
    off = {**row, "home": "Boston Celtics", "away": "Utah Jazz", "odds": {"BW1": 3.0, "BW2": 1.4}}        # far from the model
    late = {**row, "live": {**live, "played": "46:00", "remaining": "02:00", "status": "Q4", "period": "4"}}
    sim = {**row, "home": "Sharks", "away": "Tigers", "league": "BSKT CUP"}
    got = H.live_price([row, off, late, sim], games)
    assert got["games"] == 3 and got["priced"] == 1 and set(got["left_out"]) == {
        "SportyBet's live prices disagree with the model (an injury or foul trouble?)", "last 3 minutes"}
    for x in got["bets"]:
        assert x["odds"] >= H.LIVE_ODDS_MIN and x["p"] >= H.LIVE_CHANCE and B.ROLL_EDGE <= x["edge"] <= B.EDGE_MAX and x["quarter"] == "Q3"


def test_the_collector_reads_sportybets_nba():
    N = _collector()
    assert [N.nba_code("219", "", o) for o in ("4", "5")] == ["BW1", "BW2"]
    assert N.nba_code("223", "hcp=-3.5", "1714") == "BH1M35" and N.nba_code("223", "hcp=-3.5", "1715") == "BH2P35"
    assert N.nba_code("223", "hcp=1.5", "1715") == "BH2M15" and N.nba_code("225", "total=223.5", "12") == "BO2235"
    assert N.nba_code("227", "total=118.5", "13") == "BT1U1185" and N.nba_code("228", "total=115.5", "12") == "BT2O1155"
    assert N.nba_code("1", "", "1") is None
    ev = lambda tid, live=False: {"id": tid, "events": [{"eventId": "sr:match:1", "homeTeamName": "Cleveland Cavaliers",
                                                          "awayTeamName": "Indiana Pacers", "estimateStartTime": 1796169600000,
                                                          "setScore": "70:66", "playedSeconds": "30:00", "remainingTimeInPeriod": "06:00",
                                                          "matchStatus": "Q3", "period": "3",
                                                          "markets": [{"id": "219", "outcomes": [{"id": "4", "odds": "1.40", "isActive": 1},
                                                                                                 {"id": "5", "odds": "2.90", "isActive": 1}]},
                                                                      {"id": "225", "specifier": "total=237.5",
                                                                       "outcomes": [{"id": "12", "odds": "1.90", "isActive": 1},
                                                                                    {"id": "13", "odds": "1.90", "isActive": 0}]}]}]}
    rows = N.nba_rows({"data": [ev(N.NBA), ev("sr:tournament:999")]}, live=True)
    assert len(rows) == 1 and rows[0]["odds"] == {"BW1": 1.4, "BW2": 2.9, "BO2375": 1.9}
    assert rows[0]["live"] == {"score": "70:66", "played": "30:00", "remaining": "06:00", "status": "Q3", "period": "3"}
    assert rows[0]["ids"]["BO2375"] == {"event": "sr:match:1", "market": "225", "specifier": "total=237.5", "outcome": "12"}


def test_the_nba_service(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "night_end", lambda now_ms: now_ms + 20 * HR)
    from api.bets import BetsService
    from api.nba import NbaService
    monkeypatch.setenv("ANALYTIX_BETS_TOKEN", "s3cret")
    rt = SimpleNamespace(mode="live")
    rt.bets = BetsService(rt)
    svc = NbaService(rt, tmp_path / "nba.json")
    now = int(time.time() * 1000)
    espn = [{"id": "1", "start_ms": now + 14 * HR, "state": "pre", "completed": False, "home_score": None, "away_score": None,
             "home": {"team": {"displayName": "Cleveland Cavaliers"}}, "away": {"team": {"displayName": "Indiana Pacers"}}, "odds": ODDS},
            {"id": "2", "start_ms": now + 15 * HR, "state": "pre", "completed": False, "home_score": None, "away_score": None,
             "home": {"team": {"displayName": "Boston Celtics"}}, "away": {"team": {"displayName": "Utah Jazz"}},
             "odds": {**ODDS, "home_ml": -500, "away_ml": 380, "spread": -11.5}}]

    async def fetch(sport, league, date):
        return espn if date == (time.strftime("%Y%m%d", time.gmtime(time.time() - 5 * 3600))) else []
    svc.fetch_scoreboard = fetch
    asyncio.run(svc.read_espn())
    assert svc.status["espn"]["ok"] and len(svc.lined()) == 2
    svc.take({**espn[0], "state": "in", "odds": {**ODDS, "home_ml": 300}}, now + 15 * HR)        # a live line isn't kept
    assert svc.games["1"]["line"]["p_home"] > 0.5
    rows = _rows(now, _games(now))
    with pytest.raises(PermissionError):
        svc.push({"rows": rows}, "wrong")
    got = svc.push({"rows": rows, "book": "sportybet"}, "s3cret")
    assert (got["games"], got["matched"], got["espn"]) == (3, 2, 0) and len(got["espn_days"]) == 3
    svc.pass_(now)
    assert svc.book.open_pick()["home"] == "Boston Celtics" and svc.book.open_pick()["day"] == H.night_of(now)
    snap = svc.snapshot()
    assert snap["rollover"]["today"]["market"] == "BW1" and snap["tonight"] == 2 and snap["sources"]["sportybet"]["games"] == 3
    assert svc.snapshot(public=True)["rollover"]["history"] == [] and svc.snapshot(public=True)["flat_recent"] == []
    c = asyncio.run(svc.combo(1.3))
    assert c["slip"]["book"] == "sportybet" and all(H.parse(x["market"]) for x in c["slip"]["legs"])
    assert asyncio.run(svc.bundle(1.3, n=2))["tickets"]
    assert asyncio.run(svc.combo_code(1.3))["status"] == "waiting"                 # through the football page's code queue
    assert rt.bets.code_jobs("s3cret")[0]["selections"][0]["eventId"].startswith("nba:")
    assert svc.live_push({"rows": []}, "s3cret") == {"games": 0} and asyncio.run(svc.live())["fresh"]
    from api.public import OPEN_PATHS, TOKEN_PATHS
    assert {"/nba", "/api/nba", "/api/nba/live", "/api/nba/combo", "/api/nba/vet"} <= OPEN_PATHS
    assert TOKEN_PATHS["/api/nba/odds"] == ("POST",) and TOKEN_PATHS["/api/nba/live"] == ("POST",)


def test_nba_recommended(tmp_path, monkeypatch):
    from api.bets import BetsService
    from api.nba import NbaService
    monkeypatch.setenv("ANALYTIX_BETS_TOKEN", "s3cret")
    rt = SimpleNamespace(mode="live")
    rt.bets = BetsService(rt)
    svc = NbaService(rt, tmp_path / "nba.json")
    now = int(time.time() * 1000)
    games = [{**g, "t_ms": now + (3 + i) * HR} for i, g in enumerate(_games(now))]
    for g in games:
        svc.games[g["id"]] = {**g, "state": "pre", "completed": False}
    rows = _rows(now, games)
    rows[0]["odds"]["BW1"] = round(1.05 / H.chance("BW1", games[0]["line"])[0], 2)       # the Cavaliers 5% over fair
    rows[1]["odds"]["BO2375"] = round(1.04 / H.chance("BO2375", games[1]["line"])[0], 2)  # the Celtics game's total, 4% over
    svc.push({"rows": rows}, "s3cret")
    r = asyncio.run(svc.recommend(1.7))
    assert {(x["home"], x["market"]) for x in [r["single"]]} <= {("Cleveland Cavaliers", "BW1"), ("Boston Celtics", "BO2375")}
    assert r["pool"] == 2 and r["slip"] and all(x["edge"] >= H.FLAT_EDGE for x in r["slip"]["legs"])
    assert asyncio.run(svc.recommend_code(1.7, "single"))["status"] == "waiting"


def test_an_open_bet_settles_when_the_scoreboards_miss_its_game(tmp_path):
    """The 76ers v Nuggets total (won 119-103): a scoreboard day that fails doesn't stop the others, the day of an open
    bet's game is read even out of the three-day window, and a game still not final 3 hours on is asked for by its id."""
    from api.bets import BetsService
    from api.nba import NbaService
    from ingestion import intel as I
    rt = SimpleNamespace(mode="live")
    rt.bets = BetsService(rt)
    svc = NbaService(rt, tmp_path / "nba.json")
    now = int(time.time() * 1000)
    tip = now - 6 * HR
    pick = {"key": "nba:401:BO2115", "match_id": "nba:401", "home": "Philadelphia 76ers", "away": "Denver Nuggets",
            "t_ms": tip, "market": "BO2115", "book": "sportybet", "odds": 1.24, "p": 0.80, "edge": -0.01}
    svc.book.add_pick(pick, "2026-12-02", tip - 5 * HR)
    old = {**pick, "key": "nba:400:BW1", "match_id": "nba:400", "home": "Utah Jazz", "away": "Miami Heat", "t_ms": now - 3 * B.DAY}
    svc.book.add_flat(old, old["t_ms"] - HR)
    ev = {"id": "401", "competitions": [{
        "date": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(tip / 1000)), "competitors": [{"homeAway": "home", "team": {"displayName": "Philadelphia 76ers"}, "score": "119"},
                        {"homeAway": "away", "team": {"displayName": "Denver Nuggets"}, "score": "103"}],
        "status": {"type": {"state": "post", "completed": True}}}]}
    asked = []

    async def scoreboard(sport, league, date):
        asked.append(date)
        if date == time.strftime("%Y%m%d", time.gmtime(time.time() - 5 * 3600 - 86400)):
            raise RuntimeError("ESPN 503")
        return []                                                       # the game never shows on a scoreboard
    svc.fetch_scoreboard = scoreboard
    asyncio.run(svc.read_espn())
    assert len(asked) == 4 and time.strftime("%Y%m%d", time.gmtime(old["t_ms"] / 1000 - 5 * 3600)) in asked
    assert svc.status["espn"]["ok"] and "503" in svc.status["espn"]["error"]

    async def game(sport, league, espn):
        assert espn in ("401", "400")
        return I.parse_game({"header": {"id": espn, "competitions": ev["competitions"]}}, sport, league) if espn == "401" else None
    svc.fetch_game = game
    asyncio.run(svc.chase(now))
    svc.pass_(now)
    p = svc.book.picks[0]
    assert (p["status"], p["score"]) == ("won", "119-103") and svc.book.chain["day"] == 1
    assert svc._chased.keys() == {"401", "400"}
    asyncio.run(svc.chase(now + 60_000))                                # not asked again within 15 minutes
    assert I.parse_game({}, "basketball", "nba") is None


def _espn_event(eid, home, away, tip_ms, hs=None, as_=None, done=False, odds=None):
    return {"id": eid, "name": f"{away} at {home}", "date": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(tip_ms / 1000)),
            "links": [{"rel": ["summary"], "href": "x"}], "competitions": [{
                "date": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(tip_ms / 1000)), "venue": {"fullName": "Arena"},
                "competitors": [{"homeAway": "home", "score": hs, "team": {"id": "1", "displayName": home, "logo": "l"}, "leaders": [1] * 50},
                                {"homeAway": "away", "score": as_, "team": {"id": "2", "displayName": away, "logo": "l"}, "leaders": [1] * 50}],
                "status": {"type": {"state": "post" if done else "pre", "completed": done, "shortDetail": "Final" if done else "7:00 PM"}},
                "odds": odds or [], "broadcasts": [{"names": ["TV"]}] * 5}]}


def test_the_laptop_sends_espn_and_the_open_pick_settles_at_once(tmp_path):
    """ESPN turns the server away (403): the laptop reads the scoreboards with SportyBet's prices, the server takes them,
    settles the 76ers pick there and then, and tells the laptop which days to read next time."""
    from api.bets import BetsService
    from api.nba import NbaService
    from ingestion import intel as I
    N = _collector()
    rt = SimpleNamespace(mode="live")
    rt.bets = BetsService(rt)
    svc = NbaService(rt, tmp_path / "nba.json")
    now = int(time.time() * 1000)
    tip = now - 12 * HR
    pick = {"key": "nba:401910077:BO2115", "match_id": "nba:401910077", "home": "Philadelphia 76ers", "away": "Denver Nuggets",
            "t_ms": tip, "market": "BO2115", "book": "sportybet", "odds": 1.24, "p": 0.80, "edge": -0.01}
    svc.book.add_pick(pick, "2026-12-02", tip - 5 * HR)
    svc.odds = {"t_ms": now - HR, "rows": []}
    line = [{"provider": {"name": "DraftKings"}, "overUnder": 228.5, "spread": -4.5, "overOdds": -110, "underOdds": -110,
             "homeTeamOdds": {"moneyLine": -180, "spreadOdds": -110, "team": {"logo": "l"}},
             "awayTeamOdds": {"moneyLine": 150, "spreadOdds": -110, "team": {"logo": "l"}}}]
    raw = {"events": [_espn_event("401910077", "Philadelphia 76ers", "Denver Nuggets", tip, "119", "103", True),
                      _espn_event("401910099", "Atlanta Hawks", "Philadelphia 76ers", now + 30 * HR, odds=line)]}
    slim = {"events": [N.espn_slim(ev) for ev in raw["events"]]}
    full, cut = I.parse_scoreboard(raw, "basketball", "nba"), I.parse_scoreboard(slim, "basketball", "nba")
    used = lambda g: {**{k: g[k] for k in ("id", "start_ms", "state", "completed", "home_score", "away_score", "odds")},
                      "teams": (g["home"]["team"]["displayName"], g["away"]["team"]["displayName"])}
    assert [used(g) for g in full] == [used(g) for g in cut] and cut[1]["odds"]["total"] == 228.5
    assert len(json.dumps(slim)) < len(json.dumps(raw))
    day = time.strftime("%Y%m%d", time.gmtime(tip / 1000 - 5 * 3600))
    reply = svc.push({"book": "sportybet", "rows": None, "espn": {day: slim}}, "", public=False)
    p = svc.book.picks[0]
    assert (p["status"], p["score"]) == ("won", "119-103") and svc.book.chain["day"] == 1
    assert reply["espn"] == 2 and day in reply["espn_days"] and svc.odds["t_ms"] == now - HR   # SportyBet's last prices kept
    assert svc.games["401910099"]["line"] and svc.status["espn"]["ok"]

    async def blocked(sport, league, date):
        raise RuntimeError("Client error '403 Forbidden'")
    svc.fetch_scoreboard = blocked
    asyncio.run(svc.read_espn())
    assert svc.status["espn"]["ok"] and svc.status["espn"]["error"] is None          # the laptop's read stands


def test_the_laptop_reads_espn_for_the_days_the_server_asks(monkeypatch):
    N = _collector()
    sent, read = [], []
    monkeypatch.setattr(N, "read_nba", lambda s: [{"home": "a"}])
    monkeypatch.setattr(N, "sporty_session", lambda: None)
    monkeypatch.setattr(N, "read_espn", lambda days: (read.append(list(days)) or ({d: {"events": []} for d in days}, [])))
    monkeypatch.setattr(N, "send", lambda args, path, rows, **kw: (sent.append((path, rows, kw)) or json.dumps({"matched": 1, "espn_days": ["20261202"]})))
    monkeypatch.setattr(N, "_espn_days", [[]])
    N.nba_once(SimpleNamespace())
    N.nba_once(SimpleNamespace())
    assert read == [N.us_days(), ["20261202"]] and sent[0][0] == "/api/nba/odds" and set(sent[0][2]["espn"]) == set(N.us_days())
    monkeypatch.setattr(N, "read_nba", lambda s: (_ for _ in ()).throw(RuntimeError("SportyBet down")))
    N.nba_once(SimpleNamespace())
    assert sent[-1][1] is None and sent[-1][2]["espn"] == {"20261202": {"events": []}}     # ESPN still goes


def _leg(key, t_ms, p, odds, market="BW1", model=None, **k):
    return {"key": key, "match_id": key.rsplit(":", 1)[0], "home": key + " home", "away": key + " away", "t_ms": t_ms,
            "market": market, "book": "sportybet", "odds": odds, "p": p, "fair_p": p, "edge": odds * p - 1, "model": model,
            "odds_age_h": 0.2, "sharp_age_h": 1.0, "league": "NBA", **k}


def test_the_nba_machine_takes_the_nights_likeliest_and_swaps_before_tip_off(tmp_path, monkeypatch):
    """Celtics at 1.49 (65.8%) at 01:30, a 72% winner at 02:00 and an 80% total at 03:00: never under 70%, the night's
    likeliest is booked, not the earliest; an open leg is withdrawn before tip-off if under 70%, swapped for one at least
    a point likelier, and never touched once it has tipped off."""
    from api.bets import BetsService
    from api.nba import NbaService
    now = int(time.time() * 1000)
    monkeypatch.setattr(H, "night_end", lambda now_ms: now_ms + 12 * HR)
    celtics = _leg("nba:7:BW2", now + 7 * HR, 0.658, 1.49)
    knicks = _leg("nba:6:BW1", now + 7.5 * HR, 0.72, 1.37)
    total = _leg("nba:8:BU2525", now + 8.5 * HR, 0.80, 1.25, market="BU2525", model="points")
    assert H.rollover_pick([celtics], now) is None and not H.rollover_ok(celtics)          # under 70%: never a leg
    assert H.rollover_pick([celtics, knicks], now)["key"] == knicks["key"]
    assert H.rollover_pick([celtics, knicks, total], now)["key"] == total["key"]          # the likeliest, not the earliest

    def service(board):
        rt = SimpleNamespace(mode="live")
        rt.bets = BetsService(rt)
        svc = NbaService(rt, tmp_path / f"nba{len(board)}.json")
        svc.board = lambda now_ms: list(board)
        return svc

    svc = service([celtics])                                                 # booked before the floor, nothing else tonight
    old = svc.book.add_pick(celtics, H.night_of(now), now - HR)
    svc.pass_(now)
    assert old["status"] == "replaced" and svc.book.open_pick() is None and svc.book.record()["rollover"]["picks"] == 0
    board = [celtics, knicks]
    svc = service(board)
    old = svc.book.add_pick(celtics, H.night_of(now), now - HR)
    svc.pass_(now)
    assert old["status"] == "replaced" and svc.book.open_pick()["key"] == knicks["key"]
    board.append(total)                                                      # 78% as ranked vs 72%: swapped
    svc.pass_(now + 60_000)
    assert svc.book.open_pick()["key"] == total["key"] and svc.book.open_pick()["stake"] == old["stake"]
    assert [p["status"] for p in svc.book.picks] == ["replaced", "replaced", "open"] and svc.book.record()["rollover"]["picks"] == 0
    board.append(_leg("nba:9:BO2105", now + 9 * HR, 0.785, 1.26, market="BO2105"))   # half a point likelier: kept
    svc.pass_(now + 120_000)
    assert svc.book.open_pick()["key"] == total["key"]
    board.append(_leg("nba:10:BW1", now + 9 * HR, 0.84, 1.20))
    svc.pass_(now + 8.6 * HR)                                               # the open leg has tipped off: it stands
    assert svc.book.open_pick()["key"] == total["key"]


def test_an_nba_leg_whose_line_sportybet_dropped_is_replaced(tmp_path, monkeypatch):
    """Over 218.5 on Jazz v Nuggets, gone from SportyBet (its lowest Over now 223.5): withdrawn before tip-off and the
    night's likeliest qualifying leg booked; not while SportyBet's read is old (laptop off) or the game has left the list."""
    from api.bets import BetsService
    from api.nba import NbaService
    now = int(time.time() * 1000)
    monkeypatch.setattr(H, "night_end", lambda now_ms: now_ms + 12 * HR)
    jazz = _leg("nba:20:BO2185", now + 6 * HR, 0.83, 1.24, market="BO2185", model="points")
    other = _leg("nba:21:BU2305", now + 5 * HR, 0.79, 1.27, market="BU2305", model="points")
    rt = SimpleNamespace(mode="live")
    rt.bets = BetsService(rt)

    def service(odds_age_ms, rows):
        svc = NbaService(rt, tmp_path / f"nba{len(list(tmp_path.iterdir()))}.json")
        svc.board = lambda now_ms: [other]
        svc.odds = {"t_ms": now - odds_age_ms, "rows": rows}
        return svc, svc.book.add_pick(jazz, H.night_of(now), now - HR)

    row = {"home": jazz["home"], "away": jazz["away"], "t_ms": jazz["t_ms"], "odds": {"BO2235": 1.26, "BU2235": 3.89}}
    svc, leg = service(20 * 60_000, [row])
    svc.pass_(now)
    assert leg["status"] == "replaced" and svc.book.open_pick()["key"] == other["key"]
    svc, leg = service(3 * HR, [row])                                       # the laptop's read is 3 hours old: kept
    svc.pass_(now)
    assert leg["status"] == "open"
    svc, leg = service(20 * 60_000, [])                                     # the game has left SportyBet's list: kept
    svc.pass_(now)
    assert leg["status"] == "open"
    svc, leg = service(20 * 60_000, [{**row, "odds": {**row["odds"], "BO2185": 1.24}}])   # still offered: kept
    svc.pass_(now)
    assert leg["status"] == "open"
