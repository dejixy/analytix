"""
Naija: where Nigeria's money moves, sector by sector and state by state (the /naija page). Pure functions over the
research files in research/naija; api/naija.py serves them.

    sources.json        every source once: title, who published it, link, when (YYYY-MM-DD, or YYYY-MM for a month)
    prices.json         prices by state: item, state, market, level, value, unit, date, source. A price is only ever
                        compared with prices at the same level (farm gate, market, wholesale, retail, exchange), so a
                        Lagos retail price never sits against a Kano market price
    sectors/<id>.json   one card per sector. First how the money works, facts only: the pool (what is spent a year,
                        the profit in it, how many share it), the chain (each step's businesses, money in, margin,
                        profit, and the profit each business takes home) and what people are actually doing. Then
                        sections of points (each with its sources, or marked as our own reading), worked sums, the
                        verdict and the numbers to watch
    index.json          the order of the cards, and the sectors still being researched

Every number shown carries its source and its age. check() lists anything that breaks those rules, so a research file
with a missing source or a misspelt state shows up as a problem instead of a silent gap.
"""
import json
import re
from datetime import date
from pathlib import Path
from statistics import median

LEVELS = ("farm gate", "market", "wholesale", "retail", "exchange")
OLD_DAYS = 182                   # past this, a number is flagged old
RECHECK_DAYS = 31                # a card's reasoning is due a fresh look after this
REPORT_DAYS = 14                 # a state's reports within this of its newest are read together
MAP_WINDOW_DAYS = 31             # states coloured on the map: priced within a month of the item's newest price
CHEAP, DEAR = -0.05, 0.05        # coloured green or red at 5% under or over the median state

# The 36 states and the FCT on a tile grid (row, column), north at the top: a map that fits a phone
STATES = [
    ("Sokoto", "SO", 0, 1), ("Zamfara", "ZA", 0, 2), ("Katsina", "KT", 0, 3), ("Kano", "KN", 0, 4), ("Jigawa", "JI", 0, 5),
    ("Yobe", "YO", 0, 6), ("Borno", "BO", 0, 7),
    ("Kebbi", "KE", 1, 1), ("Niger", "NI", 1, 2), ("Kaduna", "KD", 1, 3), ("Bauchi", "BA", 1, 4), ("Gombe", "GO", 1, 5),
    ("Adamawa", "AD", 1, 6),
    ("Kwara", "KW", 2, 1), ("FCT", "FC", 2, 2), ("Nasarawa", "NA", 2, 3), ("Plateau", "PL", 2, 4), ("Taraba", "TA", 2, 5),
    ("Oyo", "OY", 3, 0), ("Osun", "OS", 3, 1), ("Ekiti", "EK", 3, 2), ("Kogi", "KO", 3, 3), ("Benue", "BE", 3, 4),
    ("Ogun", "OG", 4, 0), ("Ondo", "ON", 4, 1), ("Edo", "ED", 4, 2), ("Enugu", "EN", 4, 3), ("Ebonyi", "EB", 4, 4),
    ("Cross River", "CR", 4, 5),
    ("Lagos", "LA", 5, 0), ("Delta", "DE", 5, 1), ("Anambra", "AN", 5, 2), ("Imo", "IM", 5, 3), ("Abia", "AB", 5, 4),
    ("Akwa Ibom", "AK", 5, 5),
    ("Bayelsa", "BY", 6, 2), ("Rivers", "RI", 6, 3),
]
NAMES = {s[0] for s in STATES}
ALIASES = {
    "abuja": "FCT", "federal capital territory": "FCT", "fct abuja": "FCT", "akwa-ibom": "Akwa Ibom", "nassarawa": "Nasarawa",
    "cross-river": "Cross River",
    # big markets and cities people quote prices from
    "ibadan": "Oyo", "bodija": "Oyo", "dawanau": "Kano", "mile 12": "Lagos", "oyingbo": "Lagos", "daleko": "Lagos",
    "onitsha": "Anambra", "aba": "Abia", "port harcourt": "Rivers", "jos": "Plateau", "makurdi": "Benue",
    "maiduguri": "Borno", "ikara": "Kaduna", "zaria": "Kaduna", "kaura namoda": "Zamfara", "benin": "Edo",
    "benin city": "Edo", "warri": "Delta", "asaba": "Delta", "enugu city": "Enugu", "owerri": "Imo", "uyo": "Akwa Ibom",
    "calabar": "Cross River", "ilorin": "Kwara", "minna": "Niger", "lokoja": "Kogi", "akure": "Ondo", "abeokuta": "Ogun",
    "osogbo": "Osun", "ado ekiti": "Ekiti", "yola": "Adamawa", "jalingo": "Taraba", "lafia": "Nasarawa",
    "dutse": "Jigawa", "damaturu": "Yobe", "gusau": "Zamfara", "birnin kebbi": "Kebbi", "yenagoa": "Bayelsa",
    "abakaliki": "Ebonyi", "umuahia": "Abia", "awka": "Anambra",
}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


# ── dates and ages ─────────────────────────────────────────────────────────────
def parse_date(s) -> date | None:
    """YYYY-MM-DD, or YYYY-MM for a month's figure (read as the 15th, the middle of the month)."""
    if not isinstance(s, str):
        return None
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", s.strip())
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]) if m[3] else 15)
    except ValueError:
        return None


def date_label(s) -> str:
    d = parse_date(s)
    if not d:
        return "date unknown"
    return f"{MONTHS[d.month - 1]} {d.year}" if len(s.strip()) == 7 else f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def age(s, today: date) -> dict:
    """How old a dated figure is, in plain words; old past OLD_DAYS."""
    d = parse_date(s)
    if not d:
        return {"days": None, "label": "date unknown", "old": False}
    days = (today - d).days
    if days < 1:
        label = "this month" if len(s.strip()) == 7 else "today"
    elif days < 2:
        label = "yesterday"
    elif days < 45:
        label = f"{days} days old"
    else:
        label = f"{round(days / 30.4)} months old"
    return {"days": days, "label": label, "old": days > OLD_DAYS}


# ── units and places ───────────────────────────────────────────────────────────
def kg_of(unit: str) -> float | None:
    """Kilograms in a unit: "kg" 1, "tonne" 1000, "100kg bag" 100, "20kg carton" 20; None for crates, litres..."""
    u = (unit or "").strip().lower()
    if u in ("kg", "1kg"):
        return 1.0
    if u in ("tonne", "ton", "t", "metric tonne"):
        return 1000.0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*kg(?: bag| sack| carton)?", u)
    return float(m[1]) if m else None


def in_unit(value: float, unit: str, show: str) -> float | None:
    """A price per `unit` as a price per `show`, or None when the two can't be converted."""
    if (unit or "").strip().lower() == (show or "").strip().lower():
        return float(value)
    a, b = kg_of(unit), kg_of(show)
    return value / a * b if a and b else None


def state_name(s) -> str | None:
    if not isinstance(s, str):
        return None
    s = s.strip()
    if s in NAMES:
        return s
    low = s.lower().removesuffix(" state").strip()
    return next((n for n in NAMES if n.lower() == low), None) or ALIASES.get(low)


# ── loading and checking ───────────────────────────────────────────────────────
def load(folder: Path) -> dict:
    """The research files as they are on disk (a missing file reads as empty)."""
    def read(p: Path, empty):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return empty
    sectors = {}
    for p in sorted((folder / "sectors").glob("*.json")):
        sectors[p.stem] = read(p, {})
    prices = read(folder / "prices.json", {})
    return {"sources": read(folder / "sources.json", {}), "items": prices.get("items", {}), "prices": prices.get("prices", []),
            "sectors": sectors, "index": read(folder / "index.json", {})}


def check(raw: dict) -> list[str]:
    """Everything that breaks the rules: a number without a source or a date, a source nobody listed, a state or item
    nobody knows, a unit that can't be shown in the item's unit."""
    out, src, items = [], raw["sources"], raw["items"]
    for k, s in src.items():
        if not s.get("url"):
            out.append(f"source {k}: no link")
        if s.get("published") is not None and not parse_date(s["published"]):
            out.append(f"source {k}: date {s['published']!r} isn't YYYY-MM-DD or YYYY-MM")
    for i, p in enumerate(raw["prices"]):
        where = f"price {i + 1} ({p.get('item')}, {p.get('state')})"
        if p.get("item") not in items:
            out.append(f"{where}: unknown item")
        if not state_name(p.get("state")):
            out.append(f"{where}: unknown state")
        if p.get("level") not in LEVELS:
            out.append(f"{where}: level must be one of {', '.join(LEVELS)}")
        if not parse_date(p.get("date")):
            out.append(f"{where}: no date")
        if p.get("src") not in src:
            out.append(f"{where}: source {p.get('src')!r} not in sources.json")
        if p.get("type") not in (None, "FACT", "CLAIM"):
            out.append(f"{where}: type must be FACT or CLAIM")
        if _mid(p) is None:
            out.append(f"{where}: no value")
        elif p.get("item") in items and in_unit(_mid(p), p.get("unit"), items[p["item"]].get("show")) is None:
            out.append(f"{where}: {p.get('unit')!r} can't be shown as {items[p['item']].get('show')!r}")
    for sid, s in raw["sectors"].items():
        if not s.get("name"):
            out.append(f"sector {sid}: no name")
        if not parse_date(s.get("checked")):
            out.append(f"sector {sid}: no checked date")
        for sec in s.get("sections", []):
            for pt in [*sec.get("points", []), *sec.get("after", [])]:
                if not pt.get("reading") and not pt.get("src"):
                    out.append(f"sector {sid}, {sec.get('title')!r}: a point with no source (mark it reading if it's ours)")
                for k in pt.get("src", []):
                    if k not in src:
                        out.append(f"sector {sid}: source {k!r} not in sources.json")
        facts = [("pool", f) for f in s.get("pool", [])]
        for row in s.get("chain", []):
            if not row.get("step"):
                out.append(f"sector {sid}: a chain row with no step")
            facts += [(f"chain {row.get('step')!r} {k}", row[k]) for k in CHAIN_FACTS if isinstance(row.get(k), dict)]
        sh = s.get("shares")
        if sh:
            facts += [("split total", sh.get("total") or {})]
            facts += [(f"split part {p.get('label')!r}", p) for p in sh.get("parts", [])]
        for m in s.get("majors", []):
            if not m.get("name"):
                out.append(f"sector {sid}: a big player with no name")
            facts += [(f"big player {m.get('name')!r} {k}", m[k]) for k in MAJOR_FACTS if isinstance(m.get(k), dict)]
            for k in m.get("src", []):
                if k not in src:
                    out.append(f"sector {sid}: source {k!r} not in sources.json")
        for where, f in facts:
            if f.get("src") not in src:
                out.append(f"sector {sid}, {where}: source {f.get('src')!r} not in sources.json")
            if not parse_date(f.get("date")):
                out.append(f"sector {sid}, {where}: no date")
            if _mid(f) is None:
                out.append(f"sector {sid}, {where}: no value")
        for p in s.get("doing", []):
            if not p.get("reading") and not p.get("src"):
                out.append(f"sector {sid}, what people are doing: a point with no source")
            for k in p.get("src", []):
                if k not in src:
                    out.append(f"sector {sid}: source {k!r} not in sources.json")
        for n in s.get("numbers", []):
            if n.get("src") not in src:
                out.append(f"sector {sid}, number {n.get('label')!r}: source {n.get('src')!r} not in sources.json")
            if not parse_date(n.get("date")):
                out.append(f"sector {sid}, number {n.get('label')!r}: no date")
        for it in s.get("items", []):
            if it not in items:
                out.append(f"sector {sid}: item {it!r} not in prices.json")
    return out


# ── prices by state ────────────────────────────────────────────────────────────
def _mid(p: dict):
    """A price's value, or the middle of its range when only a range was reported."""
    if isinstance(p.get("value"), (int, float)):
        return p["value"]
    lo, hi = p.get("low"), p.get("high")
    return (lo + hi) / 2 if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) else None


def _usable(raw: dict) -> list[dict]:
    """Prices that pass the rules, in the item's own unit, with the state's proper name."""
    out = []
    for p in raw["prices"]:
        p = {**p, "value": _mid(p)}
        item = raw["items"].get(p.get("item"))
        st, d = state_name(p.get("state")), parse_date(p.get("date"))
        if not item or not st or not d or p.get("level") not in LEVELS or p.get("src") not in raw["sources"]:
            continue
        v = in_unit(p.get("value", 0), p.get("unit"), item.get("show")) if isinstance(p.get("value"), (int, float)) else None
        if v is None:
            continue
        conv = lambda x: in_unit(x, p.get("unit"), item.get("show")) if isinstance(x, (int, float)) else None  # noqa: E731
        out.append({**p, "state": st, "d": d, "show_value": v, "show_low": conv(p.get("low")), "show_high": conv(p.get("high"))})
    return out


def _r(x):
    return None if x is None else round(x, 2)


def _view(p: dict, raw: dict, today: date) -> dict:
    """One report."""
    s = raw["sources"][p["src"]]
    return {"value": _r(p["show_value"]), "low": _r(p["show_low"]), "high": _r(p["show_high"]), "market": p.get("market"),
            "note": p.get("note"), "type": p.get("type"), "via": p.get("via"),
            "date": p["date"], "when": date_label(p["date"]), "age": age(p["date"], today),
            "source": {"by": s.get("by"), "title": s.get("title"), "url": s.get("url")}}


def _combine(reports: list[dict], raw: dict, today: date) -> dict:
    """A state's reports read together: the middle report is its price, and the range runs from the lowest to the
    highest figure any of them gave. Newest report first."""
    reports = sorted(reports, key=lambda p: p["d"], reverse=True)
    lows = [p["show_low"] if p["show_low"] is not None else p["show_value"] for p in reports]
    highs = [p["show_high"] if p["show_high"] is not None else p["show_value"] for p in reports]
    top = _view(reports[0], raw, today)
    markets = list(dict.fromkeys(p.get("market") for p in reports if p.get("market")))
    spread = len(reports) > 1 or reports[0]["show_low"] is not None
    return {**top, "value": _r(median(p["show_value"] for p in reports)), "low": _r(min(lows)) if spread else None,
            "high": _r(max(highs)) if spread else None, "market": ", ".join(markets) or None, "n": len(reports),
            "reports": [_view(p, raw, today) for p in reports], "d": reports[0]["d"]}


def by_state(raw: dict, today: date) -> dict:
    """item → level → state → its latest price: the reports within REPORT_DAYS of the state's newest, read together.
    Each gets a map tone, cheap or dear against the median state, among states priced within MAP_WINDOW_DAYS of the
    newest price at that level; older prices are shown but not coloured."""
    grouped: dict = {}
    for p in _usable(raw):
        grouped.setdefault(p["item"], {}).setdefault(p["level"], {}).setdefault(p["state"], []).append(p)
    out = {}
    for item, levels in grouped.items():
        for level, states in levels.items():
            cells = {}
            for k, ps in states.items():
                top = max(p["d"] for p in ps)
                cells[k] = _combine([p for p in ps if (top - p["d"]).days <= REPORT_DAYS], raw, today)
            newest = max(c["d"] for c in cells.values())
            fresh = {k for k, c in cells.items() if (newest - c["d"]).days <= MAP_WINDOW_DAYS}
            mid = median(cells[k]["value"] for k in fresh) if len(fresh) >= 2 else None
            for k, c in cells.items():
                rel = c["value"] / mid - 1 if mid and k in fresh else None
                c["vs_median"] = None if rel is None else round(rel, 4)
                c["tone"] = "" if rel is None else "cheap" if rel <= CHEAP else "dear" if rel >= DEAR else "even"
                c["coloured"] = rel is not None
                del c["d"]
            out.setdefault(item, {})[level] = cells
    return out


def gaps(raw: dict, today: date) -> list[dict]:
    """For each item and level, the newest month with prices from 2+ states: the cheapest and the dearest state and the
    gap between them. Biggest gap first."""
    months: dict = {}
    for p in _usable(raw):
        key = (p["item"], p["level"], p["d"].strftime("%Y-%m"))
        months.setdefault(key, {}).setdefault(p["state"], []).append(p)
    best: dict = {}
    for (item, level, month), states in months.items():
        if len(states) >= 2 and month > best.get((item, level), ("", None))[0]:
            best[(item, level)] = (month, states)
    out = []
    for (item, level), (month, states) in best.items():
        cells = {k: _combine(ps, raw, today) for k, ps in states.items()}
        lo = min(cells, key=lambda k: cells[k]["value"])
        hi = max(cells, key=lambda k: cells[k]["value"])
        it = raw["items"][item]
        view = lambda k: {"state": k, **{a: b for a, b in cells[k].items() if a != "d"}}  # noqa: E731
        out.append({"item": item, "name": it.get("name", item), "show": it.get("show"), "level": level,
                    "month": f"{MONTHS[int(month[5:]) - 1]} {month[:4]}", "states": len(states),
                    "cheap": view(lo), "dear": view(hi),
                    "gap": round(cells[hi]["value"] / cells[lo]["value"] - 1, 4), "age": age(month, today)})
    return sorted(out, key=lambda g: -g["gap"])


# ── sector cards ───────────────────────────────────────────────────────────────
CHAIN_FACTS = ("players", "price", "revenue", "margin", "profit")
MAJOR_FACTS = ("size", "revenue", "profit", "share")


def _naira(unit) -> bool:
    return isinstance(unit, str) and unit.startswith("₦")


def _money(unit) -> bool:
    return isinstance(unit, str) and (unit.startswith("₦") or unit.startswith("US$"))


def money_map(s: dict, num, today: date) -> dict:
    """The pool, the chain and the big players, facts first. When the steps give their selling price for the same unit,
    each step keeps its price less the step before's, and its share of the end price is given. A step's profit is worked out from its revenue and a % margin when no
    source gives it, and the profit each business takes home from the step's profit and how many share it; both are
    marked as our own sums. Each step's share of the chain's profit is given when 2+ steps have a naira profit."""
    def fv(f, label=None):
        if not isinstance(f, dict):
            return None
        return {"label": label or f.get("label"), "value": _mid(f), "low": f.get("low"), "high": f.get("high"),
                "unit": f.get("unit"), "about": bool(f.get("about")), "calc": bool(f.get("calc")), "note": f.get("note"),
                "when": date_label(f.get("date")), "age": age(f.get("date"), today), "refs": num([f.get("src")])}

    pool = [v for v in (fv(f) for f in s.get("pool", [])) if v]
    rows = []
    for r in s.get("chain", []):
        row = {"step": r.get("step", ""), "who": r.get("who", ""), "note": r.get("note")}
        for k in CHAIN_FACTS:
            row[k] = fv(r.get(k))
        rev, mar = row["revenue"], row["margin"]
        if not row["profit"] and rev and mar and _naira(rev["unit"]) and (mar["unit"] or "").startswith("%"):
            row["profit"] = {**rev, "value": rev["value"] * mar["value"] / 100, "low": None, "high": None,
                             "calc": True, "note": "money in × margin"}
        prof, n = row["profit"], row["players"]
        row["each"] = None
        if prof and n and _money(prof["unit"]) and n["value"]:
            row["each"] = {**prof, "value": prof["value"] / n["value"], "low": None, "high": None, "calc": True,
                           "note": "profit ÷ how many"}
        rows.append(row)
    # how the money moves: each step's price for the same unit; a step keeps its price less the step before's
    priced = [r for r in rows if r["price"] and _naira(r["price"]["unit"])]
    same = priced and all(r["price"]["unit"] == priced[0]["price"]["unit"] for r in priced)
    final = priced[-1]["price"]["value"] if same and len(priced) >= 2 else None
    prev = None
    for r in rows:
        r["keeps"] = r["keeps_share"] = None
        if final and r in priced:
            keep = r["price"]["value"] - (prev or 0)
            r["keeps"] = {**r["price"], "value": keep, "low": None, "high": None, "calc": prev is not None,
                          "note": "its price less the step before's" if prev is not None else "its price"}
            r["keeps_share"] = keep / final
            prev = r["price"]["value"]
    split = None
    if final:
        split = {"final": priced[-1]["price"], "note": s.get("split_note"), "title": None, "end": None,
                 "rows": [{"step": r["step"], "keeps": r["keeps"], "keeps_share": r["keeps_share"]} for r in priced]}
    sh = s.get("shares")
    if sh and fv(sh.get("total")) and fv(sh["total"])["value"]:
        tot = fv(sh["total"])
        split = {"final": tot, "note": sh.get("note"), "title": sh.get("title"), "end": sh.get("end"),
                 "rows": [{"step": p.get("label", ""), "keeps": fv(p), "keeps_share": _mid(p) / tot["value"]}
                          for p in sh.get("parts", []) if _mid(p) is not None]}
    majors = []
    for mj in s.get("majors", []):
        majors.append({"name": mj.get("name", ""), "step": mj.get("step", ""), "what": mj.get("what", ""),
                       **{k: fv(mj.get(k)) for k in MAJOR_FACTS}, "refs": num(mj.get("src"))})
    priced_profit = [r for r in rows if r["profit"] and _money(r["profit"]["unit"])]
    one_unit = len({r["profit"]["unit"] for r in priced_profit}) == 1
    total = sum(r["profit"]["value"] for r in priced_profit) if len(priced_profit) >= 2 and one_unit else None
    for r in rows:
        r["share"] = (r["profit"]["value"] / total) if total and r in priced_profit else None
    doing = [{"text": p.get("text", ""), "reading": bool(p.get("reading")), "refs": num(p.get("src"))} for p in s.get("doing", [])]
    return {"pool": pool, "chain": rows, "chain_profit": total, "split": split, "majors": majors, "doing": doing}

def sector_view(sid: str, s: dict, raw: dict, today: date) -> dict:
    """A card with its sources numbered in the order they first appear, each with its age."""
    order: list[str] = []

    def num(keys):
        out = []
        for k in keys or []:
            if k in raw["sources"]:
                if k not in order:
                    order.append(k)
                out.append(order.index(k) + 1)
        return out

    def pt(p):
        return {"text": p.get("text", ""), "reading": bool(p.get("reading")), "refs": num(p.get("src"))}

    money = money_map(s, num, today)                     # numbered first: it opens the card
    sections = [{"title": sec.get("title", ""), "kind": sec.get("kind", ""), "points": [pt(p) for p in sec.get("points", [])],
                 "math": sec.get("math", []), "after": [pt(p) for p in sec.get("after", [])]} for sec in s.get("sections", [])]
    numbers = [{"label": n.get("label"), "value": n.get("value"), "unit": n.get("unit"), "about": bool(n.get("about")),
                "date": n.get("date"), "when": date_label(n.get("date")), "age": age(n.get("date"), today),
                "refs": num([n.get("src")])} for n in s.get("numbers", [])]
    sources = []
    for i, k in enumerate(order):
        src = raw["sources"][k]
        sources.append({"n": i + 1, "id": k, "title": src.get("title"), "by": src.get("by"), "url": src.get("url"), "via": src.get("via"),
                        "when": date_label(src.get("published")), "age": age(src.get("published"), today)})
    checked = age(s.get("checked"), today)
    return {"id": sid, "code": s.get("code") or "".join(c for c in sid if c.isalpha())[:4].upper(),
            "name": s.get("name", sid), "line": s.get("line", ""), "verdict": s.get("verdict") or {},
            "checked": s.get("checked"), "checked_when": date_label(s.get("checked")), "checked_age": checked,
            "recheck": checked["days"] is not None and checked["days"] > RECHECK_DAYS,
            "items": s.get("items", []), "money": money, "sections": sections, "numbers": numbers, "sources": sources}


def build(raw: dict, today: date) -> dict:
    """Everything the page shows."""
    idx = raw.get("index") or {}
    order = [k for k in idx.get("order", []) if k in raw["sectors"]] + sorted(k for k in raw["sectors"] if k not in idx.get("order", []))
    return {
        "sectors": [sector_view(k, raw["sectors"][k], raw, today) for k in order],
        "planned": [p for p in idx.get("planned", []) if isinstance(p, str)],
        "items": [{"id": k, "name": v.get("name", k), "show": v.get("show"), "note": v.get("note")} for k, v in raw["items"].items()],
        "levels": list(LEVELS),
        "states": [{"name": n, "code": c, "row": r, "col": col} for n, c, r, col in STATES],
        "prices": by_state(raw, today),
        "gaps": gaps(raw, today),
        "problems": check(raw),
    }
