import { useEffect, useState } from "react";
import { fmtTime } from "./format.js";
import { Combo, InGame, Rollover, Record, Recommend, Top, Seg, pick, odd, pct, sgn, tone, kick, naira, ago } from "./Bets.jsx";

// The NBA bets page: football's rollover, in-game section, combo builder and value bets, on SportyBet's NBA prices with
// fair chances from ESPN's pre-game lines (api/nba.py, engine/hoops.py)
const EVERY_MS = 30_000;
const NBA_KINDS = [["winner", "Winner"], ["spread", "Handicap"], ["total", "Total points"], ["team", "Team points"]];

function Value({ d }) {
  const [view, setView] = useState("value");
  const rows = view === "value" ? d.value : d.near;
  const [lo, hi, edge, stake] = d.settings.flat;
  return (
    <section className="panel">
      <Top title={d.public ? "Value bets" : "Value bets, flat stake"} facts={view === "rec" ? [] : [`${d.value.length} now`, `odds ${lo}–${hi}`, `edge ${pct(edge)}+`, d.public ? null : `${naira(stake)} a bet`]}>
        <Seg value={view} set={setView} opts={[["value", "Value"], ["near", `Everything ${lo}–${hi}`], ["rec", "Recommended"]]} />
      </Top>
      {view === "rec" ? <Recommend pub={d.public} api="/api/nba" /> : rows.length ? (
        <div className="az-scroll az-tall"><table className="az-table bt-t">
          <thead><tr><th>Tip-off</th><th>Bet</th><th className="r">Odds</th><th className="r">Fair odds</th><th className="r">Edge</th><th className="r">Chance</th></tr></thead>
          <tbody>
            {rows.map((x) => (
              <tr key={x.key}>
                <td className="muted num">{kick(x.t_ms)}</td>
                <td className="bt-name"><b>{pick(x)}</b><span className="muted az-cat">{x.home} v {x.away} · {x.sharp_src}</span></td>
                <td className="r num">{odd(x.odds)}</td>
                <td className="r num muted">{odd(x.fair_odds)}</td>
                <td className={`r num ${tone(x.edge)}`}>{sgn(x.edge)}</td>
                <td className="r num">{pct(x.p, 1)}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      ) : (
        <p className="az-note">{d.sources.board ? `None of SportyBet's ${d.sources.board} NBA prices on ESPN's lines is ${pct(edge)} or more above fair right now.`
          : d.public ? "No NBA prices right now." : "No SportyBet NBA prices matched to ESPN's lines yet: is the updated collector running?"}</p>
      )}
    </section>
  );
}

function Sources({ d, now }) {
  const e = d.sources.espn, sb = d.sources.sportybet;
  return (
    <section className="panel term-wide">
      <Top title="Sources" facts={[`${d.tonight} games tonight`, `${d.lined} with ESPN's line`]} />
      <div className="bt-kinds">
        <span><i className={`az-dot ${e.ok ? "up" : e.at ? "down" : ""}`} /> <b>ESPN's NBA lines and scores</b>{" "}
          <span className="muted" title={e.error || ""}>{e.ok ? ago(now - e.at) : e.error ? `down: ${e.error}` : "first read pending"}</span></span>
        <span><i className={`az-dot ${sb.t_ms ? "up" : ""}`} /> <b>SportyBet NBA prices</b>{" "}
          <span className="muted">{sb.t_ms ? `${ago(now - sb.t_ms)} · ${sb.games} games` : "nothing received yet"}</span></span>
      </div>
    </section>
  );
}

export default function Nba() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    document.title = "Analytix · NBA";
    let live = true;
    let timer;
    const load = async () => {
      try {
        const r = await fetch("/api/nba");
        const j = await r.json();
        if (live && r.ok) {
          setD(j);
          setError(null);
        }
      } catch {
        if (live) setError("Can't reach the Analytix server");
      }
      if (live) timer = setTimeout(load, EVERY_MS);
    };
    load();
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      live = false;
      clearTimeout(timer);
      clearInterval(tick);
    };
  }, []);
  return (
    <div className="app term az">
      <header className="topbar">
        <div className="brand">
          <span className="brand-name">ANALYTIX<span className="cursor" aria-hidden="true" /></span>
          <span className="brand-tag">bets · NBA</span>
        </div>
        <div className="header-right">
          <a className="alerts-open term-link" href="/bets">‹ Football</a>
          {d && !d.public && <a className="alerts-open term-link" href="/">‹ Dashboard</a>}
          <span className="badge" title={error || ""}>
            <span className={`dot ${error ? "critical" : "good pulse"}`} />
            {error ? "Server offline" : d?.enabled === false ? "Replay" : "Live"}
          </span>
          <span className="clock num" title="Your local time">{fmtTime(now)}</span>
        </div>
      </header>
      {!d && <div className="term-boot" role="status"><div>&gt; {error || "reading the NBA"}<span className="cursor" aria-hidden="true" /></div></div>}
      {d && (
        <div className="term-grid">
          {!d.enabled && <p className="az-note term-wide">The NBA page reads its sources in live mode only.</p>}
          <div className="tw-5 term-col"><Rollover r={d.rollover} pub={d.public} s={d.settings} title="Tonight's NBA rollover pick" /></div>
          <div className="tw-7"><InGame pub={d.public} wide={false} api="/api/nba" model="points model" /></div>
          <Combo stamp={d.now_ms} pub={d.public} api="/api/nba" kindsList={NBA_KINDS} store="analytix.nba.combo" />
          <div className="term-wide"><Value d={d} /></div>
          {!d.public && <Record rec={d.record} recent={d.flat_recent} pub={d.public} />}
          <Sources d={d} now={now} />
        </div>
      )}
    </div>
  );
}
