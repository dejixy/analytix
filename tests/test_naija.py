from datetime import date
from pathlib import Path

from engine import naija as N

TODAY = date(2026, 12, 29)
SRC = {"a": {"title": "A", "by": "A Ltd", "url": "https://a.example", "published": "2026-12-01"},
       "b": {"title": "B", "by": "B Ltd", "url": "https://b.example", "published": None}}


def _raw(prices, sectors=None, items=None):
    return {"sources": SRC, "items": items or {"maize": {"name": "Maize", "show": "100kg bag"}}, "prices": prices,
            "sectors": sectors or {}, "index": {}}


def test_the_research_files_follow_the_rules():
    """Every number on the page has a source, a date, a known state and a unit the page can show."""
    raw = N.load(Path(__file__).resolve().parents[1] / "research" / "naija")
    assert N.check(raw) == []
    page = N.build(raw, TODAY)
    assert page["sectors"] and all(s["sources"] for s in page["sectors"])
    assert len(page["states"]) == 37 and len({(s["row"], s["col"]) for s in page["states"]}) == 37   # one tile each


def test_units_convert_by_weight_and_nothing_else():
    assert N.in_unit(578_000, "tonne", "100kg bag") == 57_800
    assert round(N.in_unit(49_000, "102kg bag", "100kg bag"), 2) == 48_039.22
    assert N.in_unit(4_000, "crate", "crate") == 4_000
    assert N.in_unit(4_000, "crate", "100kg bag") is None


def test_states_by_name_alias_or_market():
    assert N.state_name("Kano State") == "Kano"
    assert N.state_name("Abuja") == "FCT"
    assert N.state_name("Bodija") == "Oyo" and N.state_name("Mile 12") == "Lagos"
    assert N.state_name("Atlantis") is None


def test_ages_say_how_old_and_flag_old_numbers():
    assert N.age("2026-12-28", TODAY)["label"] == "yesterday"
    assert N.age("2026-10", TODAY)["label"] == "2 months old"
    assert N.age("2026-03", TODAY)["old"] is True
    assert N.age(None, TODAY)["label"] == "date unknown"
    assert N.date_label("2026-10") == "Oct 2026" and N.date_label("2026-12-05") == "5 Dec 2026"


def test_check_names_every_broken_rule():
    raw = _raw([{"item": "maize", "state": "Atlantis", "level": "market", "value": 1, "unit": "crate", "date": "soon", "src": "z"}],
               {"x": {"name": "X", "checked": "2026-12-29",
                      "sections": [{"title": "T", "points": [{"text": "no source"}, {"text": "ours", "reading": True}]}]}})
    problems = " | ".join(N.check(raw))
    for bit in ("unknown state", "no date", "'z' not in sources.json", "can't be shown", "a point with no source"):
        assert bit in problems, bit
    assert problems.count("a point with no source") == 1         # the point marked as our own reading is fine


def test_prices_are_only_compared_at_the_same_level_and_month():
    """A Lagos retail price never sits against Kano's market price; the gap uses the newest month with two states."""
    raw = _raw([
        {"item": "maize", "state": "Kano", "level": "market", "value": 578_000, "unit": "tonne", "date": "2026-10", "src": "a"},
        {"item": "maize", "state": "Oyo", "level": "market", "value": 589_000, "unit": "tonne", "date": "2026-10", "src": "a"},
        {"item": "maize", "state": "Lagos", "level": "retail", "value": 785_500, "unit": "tonne", "date": "2026-10", "src": "a"},
        {"item": "maize", "state": "Kaduna", "level": "market", "value": 49_000, "unit": "102kg bag", "date": "2026-12-05", "src": "a"},
    ])
    gaps = N.gaps(raw, TODAY)
    assert len(gaps) == 1
    g = gaps[0]
    assert (g["level"], g["month"], g["cheap"]["state"], g["dear"]["state"]) == ("market", "Oct 2026", "Kano", "Oyo")
    assert g["gap"] == round(589 / 578 - 1, 4)
    cells = N.by_state(raw, TODAY)["maize"]
    assert "Lagos" not in cells["market"] and "Lagos" in cells["retail"]
    # Kaduna (December) is the only state priced within a month of the newest price, so nothing is coloured
    assert not any(c["coloured"] for c in cells["market"].values())


def test_the_map_colours_cheap_and_dear_states_against_the_median():
    rows = [{"item": "maize", "state": s, "level": "market", "value": v, "unit": "100kg bag", "date": "2026-12-20", "src": "a"}
            for s, v in (("Kano", 40_000), ("Kaduna", 50_000), ("Lagos", 70_000))]
    cells = N.by_state(_raw(rows), TODAY)["maize"]["market"]
    assert (cells["Kano"]["tone"], cells["Kaduna"]["tone"], cells["Lagos"]["tone"]) == ("cheap", "even", "dear")
    assert cells["Lagos"]["vs_median"] == 0.4


def test_a_card_numbers_its_sources_in_the_order_they_appear():
    sector = {"name": "Grain", "checked": "2026-11-01",
              "sections": [{"title": "Now", "points": [{"text": "x", "src": ["b"]}, {"text": "y", "src": ["a", "b"]}]}],
              "numbers": [{"label": "n", "value": 1, "unit": "₦", "date": "2026-12-01", "src": "a"}]}
    card = N.sector_view("grain", sector, _raw([], {"grain": sector}), TODAY)
    assert [p["refs"] for p in card["sections"][0]["points"]] == [[1], [2, 1]]
    assert [s["id"] for s in card["sources"]] == ["b", "a"] and card["sources"][0]["when"] == "date unknown"
    assert card["numbers"][0]["refs"] == [2]
    assert card["recheck"] is True                         # checked 58 days ago: due a fresh look


def test_a_states_reports_are_read_together_and_a_range_counts_as_its_middle():
    """Four Lagos onion reports between ₦150k and ₦290k: the map shows the middle one and the whole range, not just the
    newest; a report given only as a range counts as its middle."""
    rows = [{"item": "maize", "state": "Lagos", "level": "retail", "low": 280_000, "high": 290_000, "unit": "100kg bag",
             "date": "2026-12-25", "src": "a", "type": "FACT"},
            *({"item": "maize", "state": "Lagos", "level": "retail", "value": v, "unit": "100kg bag", "date": "2026-12-21", "src": "b"}
              for v in (150_000, 180_000)),
            {"item": "maize", "state": "Lagos", "level": "retail", "value": 99_000, "unit": "100kg bag", "date": "2026-11-20", "src": "a"}]
    raw = _raw(rows)
    assert N.check(raw) == []
    c = N.by_state(raw, TODAY)["maize"]["retail"]["Lagos"]
    assert (c["value"], c["low"], c["high"], c["n"]) == (180_000, 150_000, 290_000, 3)     # November's report is too old
    assert c["reports"][0]["type"] == "FACT" and c["when"] == "25 Dec 2026"


def test_the_money_map_works_out_profit_and_each_businesss_share():
    """A step's profit is money in × margin when no source gives it, profit each is that ÷ how many, and each step's
    share of the chain's profit is given; both sums are marked as ours. A source's own profit is used as given."""
    f = lambda v, u, **kw: {"value": v, "unit": u, "date": "2025-12", "src": "a", **kw}
    card = {"name": "Feed", "checked": "2026-12-20", "pool": [f(4e12, "₦ a year", label="Spent a year")],
            "chain": [{"step": "Mills", "players": f(100, "mills"), "revenue": f(1e12, "₦ a year"), "margin": f(10, "%")},
                      {"step": "Farms", "players": f(1000, "farms"), "profit": f(3e11, "₦ a year")},
                      {"step": "Shops", "revenue": f(5e11, "₦ a year")}],
            "doing": [{"text": "Batches of 1,000 birds", "src": ["b"]}, {"text": "Our reading", "reading": True}]}
    raw = _raw([], sectors={"feed": card})
    assert N.check(raw) == []
    m = N.build(raw, TODAY)["sectors"][0]["money"]
    mills, farms, shops = m["chain"]
    assert mills["profit"]["value"] == 1e11 and mills["profit"]["calc"]
    assert mills["each"]["value"] == 1e9 and mills["each"]["calc"]
    assert farms["profit"]["value"] == 3e11 and not farms["profit"]["calc"] and farms["each"]["value"] == 3e8
    assert shops["profit"] is None and shops["each"] is None and shops["share"] is None    # no margin: no sum
    assert m["chain_profit"] == 4e11 and mills["share"] == 0.25 and farms["share"] == 0.75
    assert m["pool"][0]["refs"] == [1] and m["doing"][0]["refs"] == [2]                     # numbered first, in order


def test_check_names_a_money_map_number_with_no_source_or_date():
    card = {"name": "Feed", "pool": [{"label": "Spent", "value": 1, "unit": "₦ a year", "src": "zz"}],
            "chain": [{"players": {"value": 5, "unit": "mills", "date": "2025-12", "src": "a"}}],
            "doing": [{"text": "unsourced"}]}
    problems = N.check(_raw([], sectors={"feed": card}))
    assert any("pool: source 'zz'" in p for p in problems)
    assert any("pool: no date" in p for p in problems)
    assert any("a chain row with no step" in p for p in problems)
    assert any("what people are doing: a point with no source" in p for p in problems)


def test_each_step_keeps_its_price_less_the_step_befores():
    """With every step's selling price for the same unit, a step keeps the gap to the step before, as a share of the
    end price; the big players carry their numbers and sources."""
    f = lambda v, u, **kw: {"value": v, "unit": u, "date": "2026-12", "src": "a", **kw}
    card = {"name": "Gas", "checked": "2026-12-20", "split_note": "One kg. Lagos.",
            "chain": [{"step": "Maker", "price": f(1100, "₦ a kg")}, {"step": "Depot", "price": {"low": 1190, "high": 1210,
                       "unit": "₦ a kg", "date": "2026-12", "src": "a"}}, {"step": "Shop", "price": f(1600, "₦ a kg")}],
            "majors": [{"name": "Big Co", "step": "Depot", "size": f(20000, "tonnes"), "src": ["b"]}]}
    raw = _raw([], sectors={"gas": card})
    assert N.check(raw) == []
    m = N.build(raw, TODAY)["sectors"][0]["money"]
    maker, depot, shop = m["chain"]
    assert maker["keeps"]["value"] == 1100 and not maker["keeps"]["calc"]
    assert depot["keeps"]["value"] == 100 and depot["keeps"]["calc"] and shop["keeps"]["value"] == 400
    assert shop["keeps_share"] == 0.25 and m["split"]["final"]["value"] == 1600
    assert m["majors"][0]["size"]["value"] == 20000 and m["majors"][0]["refs"]
    card["majors"].append({"size": {"value": 1, "unit": "t", "src": "a"}})
    problems = N.check(_raw([], sectors={"gas": card}))
    assert any("a big player with no name" in p for p in problems) and any("no date" in p for p in problems)


def test_a_split_given_as_parts_of_one_total():
    """A card can split one total into its parts (a barrel's costs) instead of a chain of prices; each part's share is
    its value over the total. Profit shares across the chain need one currency and period."""
    f = lambda v, u, **kw: {"value": v, "unit": u, "date": "2026-09", "src": "a", **kw}
    card = {"name": "Oil", "checked": "2026-12-20",
            "shares": {"title": "Where each dollar goes", "total": f(200, "US$ million"),
                       "parts": [{"label": "Tax", **f(50, "US$ million")}, {"label": "Fields", **f(150, "US$ million")}]},
            "chain": [{"step": "Operators", "profit": f(5e9, "₦ in nine months")},
                      {"step": "Majors", "profit": f(1e9, "US$ a quarter")}]}
    raw = _raw([], sectors={"oil": card})
    assert N.check(raw) == []
    m = N.build(raw, TODAY)["sectors"][0]["money"]
    assert [r["keeps_share"] for r in m["split"]["rows"]] == [0.25, 0.75] and m["split"]["title"] == "Where each dollar goes"
    assert m["chain_profit"] is None and all(r["share"] is None for r in m["chain"])
    card["shares"]["parts"].append({"label": "Bad", "value": 1, "unit": "US$ million", "src": "zz"})
    assert any("split part 'Bad'" in p for p in N.check(_raw([], sectors={"oil": card})))
