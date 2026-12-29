import { useEffect, useMemo, useState } from "react";
import { fmtTime } from "./format.js";

/* Naija (/naija, /api/naija): where Nigeria's money moves, sector by sector and state by state, for deciding which
   business is worth starting. Every number carries its source and its age; green and red mark edges and risks, cheap
   and dear states. The research lives in research/naija (engine/naija.py has the rules). */

const EVERY_MS = 300_000;
const TONE = { good: "up", bad: "down", careful: "" };
const naira = (v) => (v == null ? "-" : `₦${Math.round(v).toLocaleString("en-NG")}`);
const nairaDp = (v) => (v == null ? "-" : `₦${v.toLocaleString("en-NG", { maximumFractionDigits: v < 1000 ? 2 : 0 })}`);
const short = (v) => (v == null ? "" : v >= 1e6 ? `₦${(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)}M` : v >= 1e3 ? `₦${(v / 1e3).toFixed(v >= 1e5 ? 0 : 1)}k` : `₦${Math.round(v)}`);
const pct = (x) => (x == null ? "-" : `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(x !== 0 && Math.abs(x) < 0.1 ? 1 : 0)}%`);
const value = (n) => (n.unit?.startsWith("₦") ? `${n.about ? "about " : ""}${nairaDp(n.value)} ${n.unit.slice(2)}`
  : n.unit?.startsWith("US$") ? `${n.about ? "about " : ""}US$${n.value.toLocaleString("en-US")} ${n.unit.slice(4)}` : `${n.about ? "about " : ""}${n.value}${n.unit?.startsWith("%") ? "" : " "}${n.unit}`);

const Seg = ({ value: v, set, opts }) => (
  <span className="az-seg" role="group">
    {opts.map(([k, label]) => <button key={k} className={v === k ? "on" : ""} aria-pressed={v === k} onClick={() => set(k)}>{label}</button>)}
  </span>
);
const Top = ({ title, facts = [], children }) => (
  <div className="az-top">
    <h2>{title}</h2>
    {children}
    <span className="az-facts">{facts.filter(Boolean).map((f, i) => <span key={i}>{f}</span>)}</span>
  </div>
);

// "33.14% × [[6/12]]": the [[a/b]] part drawn as a fraction
function MathLine({ s }) {
  const bits = s.split(/(\[\[[^\]]+\]\])/);
  return (
    <div className="nj-math-line">
      {bits.map((b, i) => {
        const m = b.match(/^\[\[(.+)\/(.+)\]\]$/);
        return m ? <span key={i} className="nj-frac"><span>{m[1]}</span><span>{m[2]}</span></span> : <span key={i}>{b}</span>;
      })}
    </div>
  );
}

const Refs = ({ refs, sid }) => (refs?.length ? (
  <sup className="nj-refs">{refs.map((n) => <a key={n} href={`#src-${sid}-${n}`}>{n}</a>)}</sup>
) : null);

function Point({ p, sid }) {
  return <li className={p.reading ? "nj-reading" : ""}>{p.text}<Refs refs={p.refs} sid={sid} /></li>;
}

function Card({ s }) {
  const v = s.verdict || {};
  return (
    <section className="panel nj-card">
      <Top title={s.name} facts={[`researched ${s.checked_when}`, s.recheck ? "due a recheck" : null]} />
      <p className="nj-line">{s.line}</p>
      {v.word && (
        <div className="nj-verdict">
          <b className={TONE[v.tone] || ""}>{v.word}</b>
          <span>{v.text}</span>
        </div>
      )}
      {s.sections.map((sec, i) => (
        <div key={i} className={`nj-sec ${sec.kind === "edge" ? "nj-edge" : sec.kind === "risk" ? "nj-risk" : ""}`}>
          <h3>{sec.title}</h3>
          {sec.points.length > 0 && <ul>{sec.points.map((p, j) => <Point key={j} p={p} sid={s.id} />)}</ul>}
          {sec.math.length > 0 && <div className="nj-math">{sec.math.map((m, j) => <MathLine key={j} s={m} />)}</div>}
          {sec.after.length > 0 && <ul>{sec.after.map((p, j) => <Point key={j} p={p} sid={s.id} />)}</ul>}
        </div>
      ))}
      {s.numbers.length > 0 && (
        <div className="nj-sec">
          <h3>Numbers to watch</h3>
          <div className="az-scroll"><table className="az-table">
            <thead><tr><th>What</th><th className="r">Latest</th><th>When</th><th>Age</th><th /></tr></thead>
            <tbody>
              {s.numbers.map((n, i) => (
                <tr key={i}>
                  <td>{n.label}</td>
                  <td className="r num"><b>{value(n)}</b></td>
                  <td className="muted">{n.when}</td>
                  <td className={n.age.old ? "down" : "muted"}>{n.age.old ? `${n.age.label}, old` : n.age.label}</td>
                  <td><Refs refs={n.refs} sid={s.id} /></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        </div>
      )}
      <div className="nj-sec">
        <h3>Sources</h3>
        <ol className="nj-sources">
          {s.sources.map((src) => (
            <li key={src.n} id={`src-${s.id}-${src.n}`}>
              <span className="nj-n">{src.n}</span>
              <span><a href={src.url} target="_blank" rel="noreferrer">{src.title}</a>
                <span className="muted"> · {src.by} · {src.when}{src.age.days != null ? ` · ${src.age.label}` : ""}{src.via ? ` · found by ${src.via}` : ""}</span>
                {src.age.old && <span className="down"> · old</span>}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

function Sectors({ d, sel, setSel }) {
  return (
    <section className="panel">
      <Top title="Sectors" facts={[`${d.sectors.length} researched`]} />
      <div className="nj-list">
        {d.sectors.map((s) => (
          <button key={s.id} className={`nj-row ${sel?.id === s.id ? "on" : ""}`} onClick={() => setSel(s.id)}>
            <b>{s.name}</b>
            <span className={TONE[s.verdict?.tone] || ""}>{s.verdict?.word || ""}</span>
            <span className="muted">{s.checked_age.label === "today" ? "researched today" : `researched ${s.checked_age.label.replace(" old", " ago")}`}</span>
          </button>
        ))}
      </div>
      {d.planned.length > 0 && <p className="nj-planned"><span className="muted">Being researched: </span>{d.planned.join(" · ")}</p>}
    </section>
  );
}

function StateMap({ d, item, setItem }) {
  const it = d.items.find((x) => x.id === item) || d.items[0];
  const byLevel = (it && d.prices[it.id]) || {};
  const levels = d.levels.filter((l) => byLevel[l]);
  const [level, setLevel] = useState(null);
  const [tile, setTile] = useState(null);
  const lv = levels.includes(level) ? level : levels.sort((a, b) => Object.keys(byLevel[b]).length - Object.keys(byLevel[a]).length)[0];
  const cells = (lv && byLevel[lv]) || {};
  const rows = Object.entries(cells).sort((a, b) => a[1].value - b[1].value);
  const pickState = tile && cells[tile] ? tile : null;
  const cols = 8, nRows = Math.max(...d.states.map((s) => s.row)) + 1;
  return (
    <section className="panel">
      <Top title="Prices by state" facts={[it ? `a ${it.show}` : null, it?.note, `${rows.length} of 37 states priced`]}>
        {d.items.length > 1 && <Seg value={it?.id} set={(k) => { setItem(k); setTile(null); }} opts={d.items.map((x) => [x.id, x.name])} />}
        {levels.length > 1 && <Seg value={lv} set={(k) => { setLevel(k); setTile(null); }} opts={levels.map((l) => [l, l])} />}
      </Top>
      <div className="nj-mapwrap">
        <div className="nj-map" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridTemplateRows: `repeat(${nRows}, auto)` }}>
          {d.states.map((s) => {
            const c = cells[s.name];
            const a = c?.coloured ? Math.min(1, Math.abs(c.vs_median) / 0.3) : 0;
            const bg = c?.tone === "cheap" ? `rgba(47,196,147,${0.12 + 0.38 * a})` : c?.tone === "dear" ? `rgba(224,84,94,${0.12 + 0.38 * a})` : undefined;
            return (
              <button key={s.code} className={`nj-tile ${c ? "has" : ""} ${c && !c.coloured ? "stale" : ""} ${pickState === s.name ? "on" : ""}`}
                style={{ gridRow: s.row + 1, gridColumn: s.col + 1, background: bg }} title={s.name}
                onClick={() => setTile(c && pickState !== s.name ? s.name : null)} disabled={!c}>
                <span className="nj-code">{s.code}</span>
                {c && <span className="nj-px num">{short(c.value)}</span>}
              </button>
            );
          })}
        </div>
        <div className="nj-side">
          {pickState ? (() => {
            const c = cells[pickState];
            return (
              <div className="nj-pick">
                <p><b>{pickState}</b> · <b className="num">{naira(c.value)}</b> a {it.show}, {lv} price
                  {c.n > 1 ? `, the middle of ${c.n} reports (${naira(c.low)} to ${naira(c.high)})` : c.low != null ? ` (${naira(c.low)} to ${naira(c.high)})` : ""}
                  {c.coloured && c.vs_median != null ? <span className="muted"> · {pct(c.vs_median)} vs the middle state</span> : null}</p>
                <ul className="nj-reports">
                  {c.reports.map((r, i) => (
                    <li key={i}>
                      <b className="num">{r.low != null ? `${naira(r.low)} to ${naira(r.high)}` : naira(r.value)}</b>
                      {r.market ? ` · ${r.market}` : ""}{r.note ? ` · ${r.note}` : ""}
                      <span className="muted"> · {r.when} · {r.type === "CLAIM" ? "one person's word" : r.type === "FACT" ? "reported" : ""}{r.via ? " · found by Grok" : ""} · </span>
                      <a href={r.source.url} target="_blank" rel="noreferrer">{r.source.by}</a>
                    </li>
                  ))}
                </ul>
                <button className="nj-back" onClick={() => setTile(null)}>‹ All states</button>
              </div>
            );
          })() : rows.length ? (
            <div className="az-scroll"><table className="az-table">
              <thead><tr><th>State</th><th className="r">Price</th><th className="r">Range</th><th>Latest</th><th>Source</th></tr></thead>
              <tbody>
                {rows.map(([st, c]) => (
                  <tr key={st} onClick={() => setTile(st)} className="nj-click">
                    <td className={c.tone === "cheap" ? "up" : c.tone === "dear" ? "down" : ""}>{st}{c.market && c.market !== st ? <span className="muted az-cat">{c.market}</span> : null}</td>
                    <td className="r num"><b>{naira(c.value)}</b></td>
                    <td className="r num muted">{c.low != null ? `${short(c.low)}–${short(c.high)}` : ""}</td>
                    <td className="muted">{c.when}</td>
                    <td>{c.n > 1 ? <span className="muted">{c.n} reports</span> : <a href={c.source.url} target="_blank" rel="noreferrer">{c.source.by.split(" (")[0]}</a>}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          ) : <p className="az-note">No prices for this item yet.</p>}
        </div>
      </div>
    </section>
  );
}

function Gaps({ d, setItem }) {
  return (
    <section className="panel">
      <Top title="Biggest gaps between states" facts={[`${d.gaps.length} ${d.gaps.length === 1 ? "item" : "items"} with two or more states in the same month`]} />
      {d.gaps.length ? (
        <div className="az-scroll"><table className="az-table">
          <thead><tr><th>Item</th><th>Month</th><th>Cheapest</th><th className="r">Price</th><th>Dearest</th><th className="r">Price</th><th className="r">Gap</th><th className="r">States</th></tr></thead>
          <tbody>
            {d.gaps.map((g) => (
              <tr key={`${g.item}-${g.level}`} className="nj-click" onClick={() => setItem(g.item)}>
                <td><b>{g.name}</b><span className="muted az-cat">{g.level} price, a {g.show}</span></td>
                <td className="muted">{g.month}</td>
                <td className="up">{g.cheap.state}</td><td className="r num">{naira(g.cheap.value)}</td>
                <td className="down">{g.dear.state}</td><td className="r num">{naira(g.dear.value)}</td>
                <td className="r num"><b>{pct(g.gap)}</b></td>
                <td className="r num muted">{g.states}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      ) : <p className="az-note">No item has prices from two states in the same month yet.</p>}
    </section>
  );
}

export default function Naija() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [now, setNow] = useState(Date.now());
  const [selId, setSelId] = useState(() => new URLSearchParams(window.location.search).get("s"));
  const [item, setItem] = useState(null);
  useEffect(() => {
    document.title = "Analytix · Naija";
    let live = true;
    let timer;
    const load = async () => {
      try {
        const r = await fetch("/api/naija");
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
  const sel = useMemo(() => d?.sectors.find((s) => s.id === selId) || d?.sectors[0], [d, selId]);
  const pick = (id) => {
    setSelId(id);
    window.history.replaceState(null, "", `/naija?s=${id}`);
    const s = d.sectors.find((x) => x.id === id);
    if (s?.items?.length) setItem(s.items[0]);
  };
  const mapItem = item || sel?.items?.[0] || d?.items[0]?.id;
  return (
    <div className="app term az">
      <header className="topbar">
        <div className="brand">
          <span className="brand-name">ANALYTIX<span className="cursor" aria-hidden="true" /></span>
          <span className="brand-tag">naija · where the money moves</span>
        </div>
        <div className="header-right">
          {d && !d.public && <a className="alerts-open term-link" href="/">‹ Dashboard</a>}
          <span className="badge" title={error || ""}>
            <span className={`dot ${error ? "critical" : "good pulse"}`} />
            {error ? "Server offline" : "Research"}
          </span>
          <span className="clock num" title="Your local time">{fmtTime(now)}</span>
        </div>
      </header>
      {!d && <div className="term-boot" role="status"><div>&gt; {error || "reading the research"}<span className="cursor" aria-hidden="true" /></div></div>}
      {d && (
        <div className="term-grid">
          <div className="tw-4 term-col"><Sectors d={d} sel={sel} setSel={pick} /></div>
          <div className="tw-8">{sel ? <Card s={sel} /> : <section className="panel"><p className="az-note">No sector researched yet.</p></section>}</div>
          <div className="term-wide"><StateMap d={d} item={mapItem} setItem={setItem} /></div>
          <div className="term-wide"><Gaps d={d} setItem={setItem} /></div>
          {!d.public && d.problems.length > 0 && (
            <section className="panel term-wide">
              <Top title="Research checks" facts={[`${d.problems.length} to fix`]} />
              <ul className="nj-problems">{d.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
