from fastapi import APIRouter, HTTPException, Query, Request

from pydantic import BaseModel

from api.alerts import AlertError
from api.planner import PlanError
from api.positions import WatchError
from api.serializers import event_dict, explanation_dict, plan_dict
from config import WINDOWS

router = APIRouter(prefix="/api")


def _rt(request: Request):
    return request.app.state.runtime


def _pipe(request: Request, coin: str | None):
    rt = _rt(request)
    if coin is not None and coin not in rt.pipelines:
        raise HTTPException(404, f"Not watching '{coin}'. Watching {rt.coins}. Set ANALYTIX_COINS to change that.")
    return rt.pipeline(coin)


@router.get("/health")
def health(request: Request):
    rt = _rt(request)
    return {
        "status": "ok",
        "coins": {c: {"now_ms": p.state.now_ms, "engine_runs": p.analyzer.runs, "trades_buffered": len(p.state.trades)}
                  for c, p in rt.pipelines.items()},
        "other_exchanges": rt.external.status() if rt.external else None,
        "speed_since_last_report": rt.perf.report(reset=False),
        "prediction_markets": {"listed": len(rt.outcomes.markets), **rt.outcomes.feed_status(),
                               "sources": rt.outcomes.intel.public_status()}
        if rt.outcomes.enabled else None,
        "feed": rt.status.to_dict(),
    }


@router.get("/config")
def config(request: Request):
    rt = _rt(request)
    return {"coins": rt.coins, "default_coin": rt.default_coin, "mode": rt.mode, "windows": WINDOWS,
            "replay_speed": rt.speed_label}


@router.get("/snapshot")
def snapshot(request: Request, coin: str | None = None):
    _pipe(request, coin)
    return _rt(request).snapshot(coin)


@router.get("/explain/{window}")
def explain(window: str, request: Request, coin: str | None = None):
    if window not in WINDOWS:
        raise HTTPException(404, f"Unknown window '{window}'. Choose from {list(WINDOWS)}")
    ex = _pipe(request, coin).analyzer.latest.get(window)
    if ex is None:
        raise HTTPException(503, "Not enough data yet. The engine is warming up.")
    return explanation_dict(ex)


@router.get("/explain_at")
async def explain_at(request: Request, t: int, window: str = "1m", coin: str | None = None):
    """Explain the move in the window ending at moment t (exchange ms). Async on purpose: it reads the
    same buffers the feed writes to, so it runs on the event loop rather than in a worker thread."""
    if window not in WINDOWS:
        raise HTTPException(404, f"Unknown window '{window}'. Choose from {list(WINDOWS)}")
    found = _pipe(request, coin).analyzer.explain_at(window, t)
    if found is None:
        raise HTTPException(404, "That moment is outside the data in memory.")
    used, ex = found
    note = "" if used == window else f"{window} isn't in memory that far back, so this is the {used} up to that moment."
    return {"window": used, "requested": window, "at_ms": ex.end_ms, "note": note, "explanation": explanation_dict(ex)}


@router.get("/plan")
async def plan(request: Request, side: str = "long", margin: float = Query(1_000, gt=0, le=1e8),
               leverage: float = Query(5, ge=1, le=100), hours: float = Query(24, ge=0.25, le=168),
               stop: float | None = Query(None, gt=0, lt=100), target: float | None = Query(None, gt=0, le=1000),
               account: float | None = Query(None, gt=0, le=1e9), coin: str | None = None):
    """What to expect from a position before taking it: liquidation odds, path, exit spread, costs.
    `account` switches to cross margin with that account balance (≥ margin)."""
    if side not in ("long", "short"):
        raise HTTPException(400, "side must be 'long' or 'short'")
    pipe = _pipe(request, coin)
    try:
        p, pending = await _rt(request).planner.plan(pipe.coin, 1 if side == "long" else -1, margin, leverage,
                                                     hours, stop, target, account)
    except PlanError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return {**plan_dict(p), "calibration_pending": pending}


@router.get("/events")
def events(request: Request, coin: str | None = None, window: str | None = None,
           limit: int = Query(50, ge=1, le=500)):
    if window is not None and window not in WINDOWS:
        raise HTTPException(404, f"Unknown window '{window}'")
    return [event_dict(e) for e in _pipe(request, coin).analyzer.events.recent(limit, window)]


# ── alerts ──────────────────────────────────────────────────────────────────
class LevelIn(BaseModel):
    coin: str
    price: float


class TokenIn(BaseModel):
    token: str


class ChatIn(BaseModel):
    on: bool


def _alerts(request: Request):
    return _rt(request).alerts


async def _guard(fn, *args):
    try:
        out = fn(*args)
        return await out if hasattr(out, "__await__") else out
    except AlertError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/alerts")
def alerts(request: Request):
    """Alert settings (never the bot token), approved chats, and the latest alerts."""
    return _alerts(request).public()


@router.put("/alerts")
async def alerts_update(request: Request, patch: dict):
    """Change rules ({"rules": {"twap": {"on": true, "min_usd_per_hour": 2e6}}}), "cooldown_min" or "coins"."""
    return await _guard(_alerts(request).update, patch)


@router.post("/alerts/levels")
async def alerts_add_level(request: Request, body: LevelIn):
    return await _guard(_alerts(request).add_level, body.coin, body.price)


@router.delete("/alerts/levels/{level_id}")
async def alerts_remove_level(request: Request, level_id: str):
    return await _guard(_alerts(request).remove_level, level_id)


@router.post("/alerts/telegram/token")
async def alerts_token(request: Request, body: TokenIn):
    """Connect a bot (checked with Telegram's getMe). Stored on this machine only; never sent back."""
    return await _guard(_alerts(request).set_token, body.token)


@router.delete("/alerts/telegram")
async def alerts_disconnect(request: Request):
    return await _guard(_alerts(request).disconnect)


@router.post("/alerts/telegram/discover")
async def alerts_discover(request: Request):
    """List chats that have messaged the bot recently; new ones start switched off."""
    return await _guard(_alerts(request).discover)


@router.put("/alerts/telegram/chats/{chat_id}")
async def alerts_chat(request: Request, chat_id: int, body: ChatIn):
    return await _guard(_alerts(request).set_chat, chat_id, body.on)


@router.post("/alerts/telegram/test")
async def alerts_test(request: Request):
    return await _guard(_alerts(request).test)


# ── position watch ──────────────────────────────────────────────────────────
class WalletIn(BaseModel):
    address: str
    label: str = ""


def _watch(request: Request):
    return _rt(request).positions


@router.get("/positions")
def positions(request: Request):
    """Watched wallets with their open positions and each position's odds (refreshed every 20s, live mode)."""
    return _watch(request).public()


@router.post("/positions/wallets")
def positions_add(request: Request, body: WalletIn):
    try:
        return _watch(request).add(body.address, body.label)
    except WatchError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/positions/wallets/{address}")
def positions_remove(request: Request, address: str):
    try:
        return _watch(request).remove(address)
    except WatchError as exc:
        raise HTTPException(404, str(exc)) from exc


# ── scanner ─────────────────────────────────────────────────────────────────
@router.get("/news")
async def news(request: Request, hours: float = 24, coin: str | None = None):
    """Upcoming US releases (7 days) and the latest headlines and releases, with how each coin reacted."""
    return _rt(request).news.public(min(max(hours, 1), 168), coin)


@router.get("/bets")
async def bets(request: Request):
    """The bets suite: flat value bets, today's rollover pick, the paper record and the patterns."""
    return await _rt(request).bets.snapshot(public=bool(request.scope.get("analytix_public")))


@router.get("/bets/combo")
async def bets_combo(request: Request, target: float = 10, days: int = 1, least: float = 0, book: str = "", markets: str = "",
                     games: int = 0, leagues: str = ""):
    """The combo builder: the best accumulator for a total-odds target (1.1 to 1,000) over today or the next 1, 3 or 7
    days, safest games first (least=0) or with every game at least `least` likely (0.60 to 0.90), with at most `games`
    games (10, 15, 20, 25 or 30; 0: 15, or 20 for a target over 200)."""
    return await _rt(request).bets.combo(target, days, least or None, book.strip().lower()[:20] or None, _kinds(markets),
                                         games or None, _leagues(leagues))


def _leagues(leagues: str) -> tuple | None:
    """The combo builder's league picker: "E0,SP1,soccer_uefa_champs_league" (empty: every league)."""
    got = tuple(x.strip()[:60] for x in (leagues or "").split(",") if x.strip())[:40]
    return got or None


def _kinds(markets: str) -> tuple | None:
    """The combo builder's market picker: "win,o25,corners" (empty: every kind)."""
    from engine import betting as B
    got = tuple(k for k in B.KINDS if k in {m.strip().lower() for m in markets.split(",")})
    return got or None


@router.get("/bets/combo/bundle")
async def bets_combo_bundle(request: Request, target: float = 10, days: int = 1, least: float = 0, book: str = "",
                            markets: str = "", games: int = 0, leagues: str = "", tickets: int = 5):
    """The mixer bundle: `tickets` slips (2 to 10) at the target, no game on more than two of them."""
    return await _rt(request).bets.bundle(target, days, least or None, book.strip().lower()[:20] or None, _kinds(markets),
                                          games or None, _leagues(leagues), tickets)


@router.get("/bets/combo/code")
async def bets_combo_code(request: Request, target: float = 10, days: int = 1, least: float = 0, markets: str = "",
                          which: str = "slip", games: int = 0, leagues: str = "", tickets: int = 5, book: str = ""):
    """A SportyBet booking code for the combo builder's SportyBet slip at these settings, its players-to-score slip
    (which=scorers) or ticket k of the mixer bundle (which=t<k>, built on `book` as shown), made on the laptop."""
    which = which if which == "scorers" or (which[:1] == "t" and which[1:].isdigit() and len(which) <= 3) else "slip"
    return await _rt(request).bets.combo_code(target, days, least or None, bool(request.scope.get("analytix_public")),
                                              _kinds(markets), which, games or None, _leagues(leagues), tickets,
                                              book.strip().lower()[:20] or None)


@router.get("/bets/live")
async def bets_live(request: Request):
    """In-game: SportyBet's live football at odds 1.20 to 2.00, priced by the goals model from the pre-match Pinnacle
    prices, the score and the minute."""
    return await _rt(request).bets.live()


@router.post("/bets/live")
async def bets_live_push(request: Request):
    """From the laptop collector, every 30 seconds: SportyBet's games being played."""
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "send JSON")
    try:
        return _rt(request).bets.live_push(payload if isinstance(payload, dict) else {}, request.headers.get("x-bets-token", ""),
                                           bool(request.scope.get("analytix_public")))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


# ── the NBA bets page (api/nba.py) ──────────────────────────────────────────
def _nba_kinds(markets: str) -> tuple | None:
    from engine import hoops as H
    got = tuple(k for k in H.KINDS if k in {m.strip().lower() for m in markets.split(",")})
    return got or None


def _pub(request: Request) -> bool:
    return bool(request.scope.get("analytix_public"))


@router.get("/nba")
async def nba(request: Request):
    """The NBA bets page: the rollover, value bets and paper record, on SportyBet's NBA prices and ESPN's lines."""
    return _rt(request).nba.snapshot(_pub(request))


async def _json(request: Request) -> dict:
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "send JSON")
    return payload if isinstance(payload, dict) else {}


@router.post("/nba/odds")
async def nba_odds(request: Request):
    """From the laptop collector: SportyBet's NBA prices."""
    try:
        return _rt(request).nba.push(await _json(request), request.headers.get("x-bets-token", ""), _pub(request))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.get("/nba/live")
async def nba_live(request: Request):
    """In-game: SportyBet's live NBA games at odds 1.20 to 2.00, priced from ESPN's pre-game line, the score and the clock."""
    return await _rt(request).nba.live()


@router.post("/nba/live")
async def nba_live_push(request: Request):
    """From the laptop collector, every 30 seconds: SportyBet's NBA games being played."""
    try:
        return _rt(request).nba.live_push(await _json(request), request.headers.get("x-bets-token", ""), _pub(request))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.get("/nba/combo")
async def nba_combo(request: Request, target: float = 10, days: int = 1, least: float = 0, markets: str = "", games: int = 0):
    """The NBA combo builder: the best SportyBet slip for a total-odds target."""
    return await _rt(request).nba.combo(target, days, least or None, _nba_kinds(markets), games or None)


@router.get("/nba/combo/bundle")
async def nba_combo_bundle(request: Request, target: float = 10, days: int = 1, least: float = 0, markets: str = "",
                           games: int = 0, tickets: int = 5):
    """The NBA Mixer bundle: several tickets, no game on more than two."""
    return await _rt(request).nba.bundle(target, days, least or None, _nba_kinds(markets), games or None, tickets)


@router.get("/nba/combo/code")
async def nba_combo_code(request: Request, target: float = 10, days: int = 1, least: float = 0, markets: str = "",
                         which: str = "slip", games: int = 0, tickets: int = 5):
    """A SportyBet booking code for the NBA slip, or ticket k of the bundle (which=t<k>), made on the laptop."""
    which = which if which[:1] == "t" and which[1:].isdigit() and len(which) <= 3 else "slip"
    return await _rt(request).nba.combo_code(target, days, least or None, _nba_kinds(markets), which, games or None, tickets,
                                             _pub(request))


@router.get("/nba/vet")
async def nba_vet(request: Request, code: str = "", markets: str = ""):
    """The NBA Vet: a SportyBet ticket by its booking code, game by game against the NBA board."""
    return await _rt(request).nba.vet(code[:20], _nba_kinds(markets), _pub(request))


@router.get("/nba/vet/code")
async def nba_vet_code(request: Request, code: str = "", markets: str = ""):
    """A SportyBet booking code for the vetted NBA ticket."""
    return await _rt(request).nba.vet_code(code[:20], _nba_kinds(markets), _pub(request))


@router.get("/bets/recommend")
async def bets_recommend(request: Request, target: float = 2):
    """Recommended: the best single SportyBet value bet near these odds, and the likeliest slip of value bets for them."""
    return await _rt(request).bets.recommend(target)


@router.get("/bets/recommend/code")
async def bets_recommend_code(request: Request, target: float = 2, which: str = "slip"):
    """A SportyBet booking code for the recommended single bet (which=single) or slip, made on the laptop."""
    return await _rt(request).bets.recommend_code(target, "single" if which == "single" else "slip", _pub(request))


@router.get("/nba/recommend")
async def nba_recommend(request: Request, target: float = 2):
    """The NBA's Recommended: the best single value bet near these odds, and the likeliest slip of value bets."""
    return await _rt(request).nba.recommend(target)


@router.get("/nba/recommend/code")
async def nba_recommend_code(request: Request, target: float = 2, which: str = "slip"):
    return await _rt(request).nba.recommend_code(target, "single" if which == "single" else "slip", _pub(request))


@router.get("/bets/vet")
async def bets_vet(request: Request, code: str = "", markets: str = "", leagues: str = ""):
    """The Vet: a SportyBet ticket by its booking code, game by game against the board, with swaps from these markets
    and leagues (loaded from SportyBet on the laptop: ask again until it's ready)."""
    return await _rt(request).bets.vet(code[:20], _kinds(markets), _leagues(leagues), bool(request.scope.get("analytix_public")))


@router.get("/bets/vet/code")
async def bets_vet_code(request: Request, code: str = "", markets: str = "", leagues: str = ""):
    """A SportyBet booking code for the vetted ticket, made on the laptop."""
    return await _rt(request).bets.vet_code(code[:20], _kinds(markets), _leagues(leagues), bool(request.scope.get("analytix_public")))


@router.get("/bets/vet-jobs")
async def bets_vet_jobs(request: Request):
    """For the laptop collector: booking codes waiting to be loaded from SportyBet for the Vet."""
    try:
        return _rt(request).bets.vet_jobs(request.headers.get("x-bets-token", ""), bool(request.scope.get("analytix_public")))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.post("/bets/vet-jobs")
async def bets_vet_done(request: Request):
    """From the laptop collector: a ticket's games as SportyBet sent them (or its error)."""
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "send JSON")
    try:
        return _rt(request).bets.vet_done(payload if isinstance(payload, dict) else {}, request.headers.get("x-bets-token", ""),
                                          bool(request.scope.get("analytix_public")))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.get("/bets/lane/code")
async def bets_lane_code(request: Request, lane: str = ""):
    """A SportyBet booking code for a friend's rollover slip (George's or Muiz's), made on the laptop."""
    return await _rt(request).bets.lane_code(lane.strip().lower()[:20], bool(request.scope.get("analytix_public")))


@router.get("/bets/code-jobs")
async def bets_code_jobs(request: Request):
    """For the laptop collector: SportyBet slips waiting for a booking code."""
    try:
        return _rt(request).bets.code_jobs(request.headers.get("x-bets-token", ""), bool(request.scope.get("analytix_public")))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.post("/bets/code-jobs")
async def bets_code_done(request: Request):
    """From the laptop collector: SportyBet's booking code (or its error) for a waiting slip."""
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "send JSON")
    try:
        return _rt(request).bets.code_done(payload if isinstance(payload, dict) else {}, request.headers.get("x-bets-token", ""),
                                           bool(request.scope.get("analytix_public")))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.post("/bets/odds")
async def bets_odds(request: Request):
    """Nigerian bookmakers' odds, pushed from a laptop in Nigeria by scripts/naijaOdds.py (through the SSH tunnel, or
    through the public link when ANALYTIX_BETS_TOKEN is set)."""
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "send JSON")
    try:
        return await _rt(request).bets.push(payload if isinstance(payload, dict) else {}, request.headers.get("x-bets-token", ""),
                                            bool(request.scope.get("analytix_public")))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/analyzer")
async def analyzer(request: Request):
    """The Analyzer: fees by category and chain, what's heating up, and who is making money where it's public."""
    return _rt(request).analyzer.public()


@router.get("/analyzer/chain")
async def analyzer_chain(request: Request, name: str, metric: str = "fees"):
    """What's driving one chain: its biggest protocols and its busiest pools by 24 h volume."""
    return await _rt(request).analyzer.chain(name[:40], metric if metric in ("fees", "revenue", "volume") else "fees")


@router.get("/analyzer/heating")
async def analyzer_heating(request: Request, category: str = "memes"):
    """Tokens heating up right now across the main chains (a fixed rule on the last hour against the day)."""
    return await _rt(request).analyzer.heating(category[:20])


@router.get("/analyzer/assets")
async def analyzer_assets(request: Request, slug: str, name: str = "", category: str = "", chain: str = ""):
    """What is moving inside one protocol: its busiest pools, markets or collections, by its kind."""
    return await _rt(request).analyzer.assets(slug[:80], (name or slug)[:80], category[:20], chain[:40])


@router.get("/analyzer/protocol")
async def analyzer_protocol(request: Request, slug: str, metric: str = "fees"):
    """One protocol's last 90 days of fees, revenue or volume."""
    return await _rt(request).analyzer.protocol(slug[:80], metric if metric in ("fees", "revenue", "volume") else "fees")


@router.get("/edges")
async def edges(request: Request, have: int | None = None):
    """The edge terminal: trade.xyz commodities and currencies, the weekend record, the oil roll, what's coming up.
    `have`: the hourly-history version the page already holds; its slow parts are left out if unchanged."""
    return _rt(request).edges.public(have=have)


@router.get("/edges/trades")
async def edge_trades(request: Request, since: int | None = None, min_usd: float = 1000):
    """The edge markets' taker orders since `since` (ms), for the live bubble map."""
    return _rt(request).edges.trades_public(since, max(min_usd, 0))


@router.get("/edges/flow")
async def edge_flow(request: Request, minutes: float = 60):
    """The flow river: every edge market's dollars bought and sold by takers, step by step, with its normal pace."""
    return _rt(request).edges.flow_public(minutes)


@router.get("/regime")
async def regime(request: Request):
    """Each coin's loud-market gauge: quiet / middle / loud and the move to expect over the next 30 minutes."""
    return _rt(request).regime.public()


@router.get("/scanner")
def scanner(request: Request):
    """Every Hyperliquid perp, most unusual first, with the reasons (live mode)."""
    return _rt(request).scanner.public()


# ── prediction markets (HIP-4 outcomes) ─────────────────────────────────────
@router.get("/outcomes")
async def outcomes(request: Request):
    """Every prediction market on Hyperliquid (Outcome, trade.xyz and any other venue), with live odds. Async on
    purpose: it reads what the feed writes, so it runs on the event loop rather than in a worker thread."""
    return _rt(request).outcomes.public()


@router.get("/outcomes/questions/{question_id}")
async def outcome_question(request: Request, question_id: int, range: str = "12h"):
    """One event (a question: several outcomes, exactly one ends Yes): every outcome's odds, the add-up check,
    and the five likeliest outcomes' odds over time on one chart."""
    svc = _rt(request).outcomes
    if not svc.enabled:
        raise HTTPException(404, "Prediction markets are read live, so they only show in live mode.")
    d = await svc.question_detail(question_id, range)
    if d is None:
        raise HTTPException(404, "That event isn't listed any more. It may have settled.")
    return d


@router.get("/outcomes/{outcome_id}")
async def outcome(request: Request, outcome_id: int, range: str = "12h"):
    """One market's page: odds history, book, trades, who is trading, fair odds for price markets."""
    svc = _rt(request).outcomes
    if not svc.enabled:
        raise HTTPException(404, "Prediction markets are read live, so they only show in live mode.")
    d = await svc.detail(outcome_id, range)
    if d is None:
        raise HTTPException(404, "That market isn't listed any more. It may have settled.")
    return d


# ── hold clock (very high leverage) ─────────────────────────────────────────
@router.get("/hold")
async def hold(request: Request, coin: str | None = None, side: str = "long",
               leverage: float = Query(800, ge=2, le=2000), target_pct: float | None = Query(None, gt=0, le=10_000),
               entry: float | None = Query(None, gt=0), bust: float | None = Query(None, gt=0),
               buffer_bps: float = Query(0.0, ge=0, le=100)):
    """How long a very high-leverage position survives, from the last 24 hours of the real best bid and ask:
    survival odds by hold time, fill drift, the target-vs-bust race and the tape right now."""
    rt = _rt(request)
    if side not in ("long", "short"):
        raise HTTPException(400, "side must be 'long' or 'short'")
    if not rt.hold.enabled:
        raise HTTPException(404, "The hold clock reads the live book, so it only runs in live mode.")
    coin = coin or rt.default_coin
    if coin not in rt.coins:
        raise HTTPException(404, f"The hold clock covers {rt.coins}.")
    if entry and bust and (bust >= entry) == (side == "long"):
        raise HTTPException(400, "For a long the bust price is below the entry; for a short, above it.")
    return await rt.hold.read(coin, 1 if side == "long" else -1, leverage, target_pct, entry, bust, buffer_bps)


# ── sentiment check (five years of "when it looked like this") ───────────────
@router.get("/sentiment")
async def sentiment(request: Request, coin: str = "BTC"):
    """What price did next, from 10 seconds to 24 hours, when the market looked like it does now: cases, how many
    finished higher, the move's spread, dips and rises, which conditions were matched and whether the lean held up on
    later years."""
    coin = coin.upper()
    if not coin.isalnum() or len(coin) > 12:
        raise HTTPException(400, "coin: letters and digits only")
    try:
        return await _rt(request).sentiment.read(coin)
    except Exception as exc:                                           # noqa: BLE001 - Binance and Bybit both down
        raise HTTPException(503, f"Couldn't read the market right now ({type(exc).__name__}).") from exc


# ── the bot: baskets of strategies ─────────────────────────────────────────
def _bot_call(fn, *args):
    from api.bot import BotError
    try:
        return fn(*args)
    except BotError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/bot")
async def bot(request: Request, basket: str | None = None):
    """One basket of the bot (the first shown when none is named): what it's doing, its record and its shadow balance,
    plus the list of baskets shown in the panel. Hidden baskets can still be read by name."""
    return _bot_call(_rt(request).bot.public, basket)


@router.get("/bot/history")
async def bot_history(request: Request, basket: str | None = None, days: float | None = None):
    """Every closed trade of a basket that keeps a full history (Degen) over the last `days`, newest first."""
    return _bot_call(_rt(request).bot.history, basket, days if days and days > 0 else None)


@router.put("/bot/settings")
async def bot_settings(request: Request, patch: dict, basket: str | None = None):
    """Change a basket's settings. Balance, leverage, margin or hold restart its shadow balance."""
    return _bot_call(_rt(request).bot.save_settings, basket, patch)


@router.post("/bot/reset")
async def bot_reset(request: Request, basket: str | None = None):
    """Start a basket's shadow balance again from its set balance. Its record is kept."""
    return _bot_call(_rt(request).bot.reset_shadow, basket)
