"""
Single source of truth for every tunable in Analytix.

Rule: if a number changes behaviour, it lives here and everything else imports
it. Add a timeframe to WINDOWS and the buffers, engine, API and frontend all
pick it up; nothing else needs editing.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# ── Market ──────────────────────────────────────────────────────────────────
# Hyperliquid coin names are case-sensitive (e.g. "kPEPE"), so no .upper().
COINS: list[str] = [c.strip() for c in os.getenv("ANALYTIX_COINS", "ETH,BTC,SOL,HYPE").split(",") if c.strip()]
COIN = os.getenv("ANALYTIX_COIN", COINS[0] if COINS else "ETH")   # selected by default
if COIN not in COINS:
    COINS.insert(0, COIN)
HL_WS_URL = os.getenv("ANALYTIX_WS_URL", "wss://api.hyperliquid.xyz/ws")
HL_INFO_URL = os.getenv("ANALYTIX_INFO_URL", "https://api.hyperliquid.xyz/info")
# Other exchanges' prices, for "where did the move start?" (live mode; empty ANALYTIX_EXTERNAL turns it off)
EXTERNAL_VENUES = tuple(v.strip() for v in os.getenv("ANALYTIX_EXTERNAL", "binance,bybit,lighter").split(",")
                        if v.strip())
BINANCE_WS_URL = os.getenv("ANALYTIX_BINANCE_WS", "wss://fstream.binance.com/stream")
BYBIT_WS_URL = os.getenv("ANALYTIX_BYBIT_WS", "wss://stream.bybit.com/v5/public/linear")
# Lighter (zero-fee perps) is recorded only, for the study of trading there: it never reaches the dashboard
LIGHTER_WS_URL = os.getenv("ANALYTIX_LIGHTER_WS", "wss://mainnet.zklighter.elliot.ai/stream?readonly=true")
LIGHTER_API_URL = os.getenv("ANALYTIX_LIGHTER_API", "https://mainnet.zklighter.elliot.ai")
LIGHTER_MARKETS = os.getenv("ANALYTIX_LIGHTER_MARKETS", "")     # "ETH:0,BTC:1": skips the lookup if set

# ── Timeframes ──────────────────────────────────────────────────────────────
WINDOWS: dict[str, int] = {
    "1m": 60,
    "10m": 600,
    "60m": 3600,
    "6h": 6 * 3600,
    "12h": 12 * 3600,
    "24h": 24 * 3600,
    "1w": 7 * 86400,
}
MAX_WINDOW_S = max(WINDOWS.values())

# Two data tiers. Windows up to an hour read tick-level buffers (every trade,
# every book update). Longer windows read one-minute bars: an hour of trades
# per coin is already the biggest thing in memory; a week of them wouldn't fit.
TICK_WINDOW_MAX_S = 3600
TICK_WINDOWS = {k: v for k, v in WINDOWS.items() if v <= TICK_WINDOW_MAX_S}
BAR_WINDOWS = {k: v for k, v in WINDOWS.items() if v > TICK_WINDOW_MAX_S}
MAX_TICK_WINDOW_S = max(TICK_WINDOWS.values())

# Tick buffers keep the longest tick window plus a margin, so it can still find
# the book / funding state *as of* its start.
BUFFER_MARGIN_S = 30
HISTORY_SECONDS = MAX_TICK_WINDOW_S + BUFFER_MARGIN_S

# Minute bars keep the longest window plus an hour.
BAR_SECONDS = 60
BAR_HISTORY_S = MAX_WINDOW_S + 3600
BAR_KEEP_DAYS = float(os.getenv("ANALYTIX_BAR_KEEP_DAYS", "8"))   # minute bars kept on disk (the loud-market gauge)
BACKFILL_INTERVAL = "5m"            # Hyperliquid serves the last 5000 candles: 5m covers ~17 days
BACKFILL_ENABLED = os.getenv("ANALYTIX_BACKFILL", "1") == "1"
BARS_DB = Path(os.getenv("ANALYTIX_BARS_DB", str(ROOT / "data" / "bars.sqlite")))
# Big traders' positions and liquidation prices, collected for the liquidation-map study (api/liqmap.py). Empty = off.
POSITIONS_DB = Path(os.getenv("ANALYTIX_POSITIONS_DB", str(ROOT / "data" / "positions.sqlite"))) if os.getenv("ANALYTIX_POSITIONS_DB", "x") else None

# ── Cadence ─────────────────────────────────────────────────────────────────
ANALYSIS_INTERVAL_MS = 1_000   # engine runs once per *exchange* second
# Long windows barely change second to second, so each window is recomputed at
# most every seconds/WINDOW_REFRESH_DIVISOR: 1m every 1s, 10m every ~2s, 60m every 10s,
# capped at MAX_REFRESH_MS so the 6h–1w cards still tick along.
WINDOW_REFRESH_DIVISOR = 360
MAX_REFRESH_MS = 15_000
CHART_POINTS = 900             # the price chart is downsampled to about this many points
BROADCAST_INTERVAL_S = 0.5     # API pushes to browsers twice per *wall* second
STALE_AFTER_S = 5.0            # ingestion flags the feed stale after this much silence
PING_INTERVAL_S = 20.0         # Hyperliquid drops idle sockets after ~60s

# ── Order book ──────────────────────────────────────────────────────────────
BOOK_LEVELS_SHOWN = 12         # levels per side sent to the frontend
DEPTH_BAND_BPS = 25.0          # "near-touch" depth = liquidity within this band of mid

# ── Move significance ───────────────────────────────────────────────────────
# A move is judged against the market's own recent volatility (a z-score),
# with an absolute floor so a dead market doesn't flag 1-tick wiggles.
DEFAULT_SIGMA_1S_BPS = 1.0     # fallback until enough history exists
MIN_SIGMA_SAMPLES = 60
MIN_NOTABLE_BPS_PER_SQRT_MIN = 3.0
NOTABLE_Z = 1.5
SIGNIFICANT_Z = 2.5

# ── Signals ─────────────────────────────────────────────────────────────────
MIN_DRIVER_STRENGTH = 0.25     # below this a signal is noise, not a driver
IMBALANCE_FULL_STRENGTH = 0.4  # (buy-sell)/(buy+sell) at which flow strength saturates
DEPTH_FULL_STRENGTH = 0.6      # relative depth shift at which depth strength saturates
OI_REF_PCT_PER_SQRT_MIN = 0.3  # OI change that counts as "full strength" for a 1m window
CROWDED_FUNDING_APR = 20.0     # |funding| above this (annualised %) = crowded side

# Sweeps / liquidations (heuristic, see signals/liquidations.py)
MIN_SWEEP_NOTIONAL = 50_000    # USD floor for a single aggressive order to count as a sweep
SWEEP_NOTIONAL_PCTL = 0.97     # ...and it must be in the top 3% of recent orders
SWEEP_MIN_LEVELS = 3           # ...or walk at least this many price levels
CASCADE_MIN_SWEEPS = 3         # same-side sweeps chained together = cascade
CASCADE_MAX_GAP_MS = 4_000
# Optional: known liquidator addresses (comma separated). Trades touching them
# are flagged as confirmed liquidations instead of "liquidation-like".
LIQUIDATOR_ADDRESSES = {
    a.strip().lower()
    for a in os.getenv("ANALYTIX_LIQUIDATORS", "").split(",")
    if a.strip()
}

# ── Event log ───────────────────────────────────────────────────────────────
EVENT_LOG_SIZE = 200

# ── Runtime mode ────────────────────────────────────────────────────────────
MODE = os.getenv("ANALYTIX_MODE", "live")            # "live" | "replay"
REPLAY_FILE = Path(os.getenv("ANALYTIX_REPLAY_FILE", ROOT / "data" / "sampleSession.jsonl"))
REPLAY_SPEED = float(os.getenv("ANALYTIX_REPLAY_SPEED", "4"))
REPLAY_LOOP = os.getenv("ANALYTIX_REPLAY_LOOP", "1") == "1"
RECORD_FILE = os.getenv("ANALYTIX_RECORD_FILE")      # live mode: also record raw messages to this one file
RECORD = os.getenv("ANALYTIX_RECORD", "0") == "1"    # live mode: also record to hourly files in RECORD_DIR
RECORD_DIR = Path(os.getenv("ANALYTIX_RECORD_DIR", str(ROOT / "data" / "recordings")))
RECORD_MIN_FREE_GB = float(os.getenv("ANALYTIX_RECORD_MIN_FREE_GB", "2"))   # pause recording below this much free disk
# News (api/news.py): the US economic calendar and crypto headlines, kept in NEWS_FILE; ANALYTIX_NEWS=0 turns it off
NEWS = os.getenv("ANALYTIX_NEWS", "1") == "1"
NEWS_FILE = Path(os.getenv("ANALYTIX_NEWS_FILE", str(ROOT / "data" / "news.jsonl")))
# Long-tail coins, recorded only (api/longtail.py): mid-volume perps for studies, in their own folder so replays of
# the main recordings stay in time order. On whenever the main feed is recorded; ANALYTIX_LONGTAIL=0 turns it off
LONGTAIL = os.getenv("ANALYTIX_LONGTAIL", "1") == "1"
LONGTAIL_DIR = Path(os.getenv("ANALYTIX_LONGTAIL_DIR", str(ROOT / "data" / "recordings_longtail")))
LONGTAIL_N = int(os.getenv("ANALYTIX_LONGTAIL_N", "20"))                 # how many coins
LONGTAIL_SKIP = int(os.getenv("ANALYTIX_LONGTAIL_SKIP", "5"))            # skip the busiest coins after the main ones
LONGTAIL_MIN_USD = float(os.getenv("ANALYTIX_LONGTAIL_MIN_USD", "2e6"))  # 24h volume a coin needs
LONGTAIL_COINS = [c.strip() for c in os.getenv("ANALYTIX_LONGTAIL_COINS", "").split(",") if c.strip()]  # or pick by hand
# Builder-deployed (HIP-3) markets for the event-edge studies, recorded on the long-tail socket whenever it runs:
# trade.xyz's oil (WTI is "CL" in the API, "WTIOIL" on screen), gold and silver (24/7 on Hyperliquid while
# CME/ICE are shut), its yen and euro, and the dollar index. Names are
# checked against each builder's market list at start; missing ones are logged and skipped
EDGE_COINS = [c.strip() for c in os.getenv("ANALYTIX_EDGE_COINS",
                                           "xyz:CL,xyz:BRENTOIL,xyz:GOLD,xyz:SILVER,xyz:JPY,xyz:EUR,xyz:DXY").split(",")
              if c.strip()]
# The edge terminal's change log (moves, sessions, the roll, flow surges), kept here so it survives reloads and restarts
EDGE_LOG_FILE = Path(os.getenv("ANALYTIX_EDGE_LOG_FILE", str(ROOT / "data" / "edge_log.json")))
STORE_DIR = Path(os.path.expanduser(os.getenv("ANALYTIX_STORE_DIR", str(ROOT / "data" / "store"))))  # fast columns
                                                     # built from the recordings for studies (scripts/buildStore.py)
FRONTEND_DIST = ROOT / "frontend" / "dist"
ALERTS_FILE = Path(os.getenv("ANALYTIX_ALERTS_FILE", str(ROOT / "data" / "alerts.json")))   # alert settings + Telegram
WATCH_FILE = Path(os.getenv("ANALYTIX_WATCH_FILE", str(ROOT / "data" / "watch.json")))      # position watch wallets
WATCHERS_FILE = Path(os.getenv("ANALYTIX_WATCHERS_FILE", str(ROOT / "data" / "watchers.json")))   # watcher tickets
ANALYZER_SCREEN_LOG = Path(os.getenv("ANALYTIX_SCREEN_LOG", str(ROOT / "data" / "analyzer_screen.jsonl")))  # daily screens
ANALYZER_HEAT_LOG = Path(os.getenv("ANALYTIX_HEAT_LOG", str(ROOT / "data" / "analyzer_heating.jsonl")))   # tokens flagged
BETS_FILE = Path(os.getenv("ANALYTIX_BETS_FILE", str(ROOT / "data" / "bets.json")))              # the paper bets
BETS_ODDS_FILE = Path(os.getenv("ANALYTIX_BETS_ODDS_FILE", str(ROOT / "data" / "bets_odds.json")))  # last Nigerian odds
BETS_SHARP_FILE = Path(os.getenv("ANALYTIX_BETS_SHARP_FILE", str(ROOT / "data" / "bets_sharp.json")))  # last sharp read
NBA_FILE = Path(os.getenv("ANALYTIX_NBA_FILE", str(ROOT / "data" / "bets_nba.json")))          # the NBA paper bets
ANALYZER_DUNE_FILE = Path(os.getenv("ANALYTIX_DUNE_FILE", str(ROOT / "data" / "analyzer_dune.json")))  # Dune queries
BOT_FILE = Path(os.getenv("ANALYTIX_BOT_FILE", str(ROOT / "data" / "bot.json")))            # the trading bot's rules
# Baskets shown in the bot panel, in order. The others keep running and recording in the background, silently: no
# banner, no Telegram ("twap,informed,degen" shows them all again)
BOT_SHOWN = tuple(k.strip() for k in os.getenv("ANALYTIX_BOT_SHOWN", "degen").split(",") if k.strip())
