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
// ₦4.20tn, ₦950bn, ₦12.5M, ₦7,652 a bird; counts as 12,400 farms
const big = (f) => {
  if (!f || f.value == null) return null;
  const v = f.value, u = f.unit || "";
  const one = (x) => (x >= 1e12 ? `${(x / 1e12).toFixed(x >= 1e13 ? 1 : 2)}tn` : x >= 1e9 ? `${(x / 1e9).toFixed(x >= 1e11 ? 0 : 1)}bn`
    : x >= 1e6 ? `${(x / 1e6).toFixed(x >= 1e8 ? 0 : 1)}M` : x < 100 && !Number.isInteger(x) ? String(+x.toFixed(2))
    : Math.round(x).toLocaleString("en-NG")).replace(/(\.\d*?)0+(tn|bn|M)$/, "$1$2").replace(/\.(tn|bn|M)$/, "$1");
  const range = f.low != null && f.high != null;
  if (u.startsWith("₦") || u.startsWith("US$")) {
    const sym = u.startsWith("₦") ? "₦" : "$";
    const rest = u.slice(sym === "₦" ? 1 : 3).trim();
    const n = range ? `${sym}${one(f.low)}–${one(f.high)}` : `${v < 0 ? "−" : ""}${sym}${one(Math.abs(v))}`;
    return `${f.about ? "about " : ""}${n}${rest ? ` ${rest}` : ""}`;
  }
  if (u.startsWith("%")) return `${range ? `${f.low}–${f.high}` : v}${u}`;
  return `${f.about ? "about " : ""}${range ? `${one(f.low)}–${one(f.high)}` : one(v)}${u ? ` ${u}` : ""}`;
};
const parts = (f) => {
  const t = big(f);
  if (!t) return [t, ""];
  if (f.unit?.startsWith("%")) return [t.slice(0, t.indexOf("%") + 1), f.unit.slice(1).trim()];
  const m = t.match(/^((?:about )?[^ ]+)(?: (.*))?$/);
  return m ? [m[1], m[2] || ""] : [t, ""];
};
const Big = ({ f }) => {
  const [n, u] = parts(f);
  return <>{<b className="num">{n}</b>}{u && <span className="nj-unit">{u}</span>}</>;
};
const pct = (x) => (x == null ? "-" : `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(x !== 0 && Math.abs(x) < 0.1 ? 1 : 0)}%`);
const value = (n) => (n.unit?.startsWith("₦") ? `${n.about ? "about " : ""}${nairaDp(n.value)} ${n.unit.slice(2)}`
  : n.unit?.startsWith("US$") ? `${n.about ? "about " : ""}US$${n.value.toLocaleString("en-US")} ${n.unit.slice(4)}` : `${n.about ? "about " : ""}${typeof n.value === "number" ? n.value.toLocaleString("en-NG") : n.value}${n.unit?.startsWith("%") ? "" : " "}${n.unit}`);

const viaName = (v) => (!v ? null : /grok/i.test(v) ? "Grok" : /duet/i.test(v) ? "Duet" : v);
const pad2 = (i) => String(i).padStart(2, "0");
const median = (xs) => {
  const v = [...xs].sort((a, b) => a - b), m = Math.floor(v.length / 2);
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
};

const Seg = ({ value: v, set, opts }) => (
  <span className="az-seg" role="group">
    {opts.map(([k, label]) => <button key={k} className={v === k ? "on" : ""} aria-pressed={v === k} onClick={() => set(k)}>{label}</button>)}
  </span>
);

// The terminal's panel bar: a green code, the title, controls, then key / value segments on the right
const Head = ({ code, title, meta = [], children }) => (
  <div className="nj-head">
    <h2><span className="nj-code">{code}</span>{title}</h2>
    {children}
    {meta.filter(Boolean).length > 0 && (
      <dl className="nj-meta">{meta.filter(Boolean).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    )}
  </div>
);

const Stage = ({ n, children }) => <div className="nj-stage"><span className="num">{pad2(n)}</span>{children}</div>;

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

function Cell({ f, sid }) {
  const v = big(f);
  if (!v) return <span className="nj-none">not found yet</span>;
  return (
    <span title={[f.note, f.when, f.calc ? "our sum" : ""].filter(Boolean).join(" · ")}>
      <b className="num">{v}</b>{f.calc ? <span className="muted"> sum</span> : null}<Refs refs={f.refs} sid={sid} />
    </span>
  );
}

// one hue, light to strong by share; dark text on the strong segments, white on the light ones
const splitTone = (k) => ({ background: `rgba(47, 196, 147, ${0.22 + 0.78 * k})`, color: k > 0.55 ? "#04110c" : "var(--t-ink)" });

// ── how the money works: the pool, where each naira goes, the chain, the big players, what people are doing ───
const CHAIN_COLS = [
  ["players", "How many"], ["price", "Sells at"], ["keeps", "Keeps"], ["margin", "Margin"],
  ["revenue", "Money in"], ["profit", "Profit"], ["each", "Profit each"],
];
const MAJOR_COLS = [["size", "Size"], ["revenue", "Revenue"], ["profit", "Profit"], ["share", "Share"]];
const pctOf = (x) => `${x < 0 ? "−" : ""}${Math.round(Math.abs(x) * 100)}%`;

function Split({ m }) {
  const rows = m.split?.rows || [];
  if (!m.split || rows.length < 2) return null;
  const top = Math.max(...rows.map((r) => r.keeps_share));
  const [label] = (m.split.note || "").split(/(?<=\.)\s/);
  return (
    <div className="nj-cut">
      <div className="nj-cut-top">
        <span className="nj-k">{m.split.title || "Where each naira goes"}</span>
        <span className="muted" title={m.split.note || ""}>{label}</span>
        <span className="nj-cut-end"><span className="muted">{m.split.end || "buyer pays"} </span><Big f={m.split.final} /></span>
      </div>
      <div className="nj-cut-bar" role="img" aria-label="Each part's slice of the total">
        {rows.filter((r) => r.keeps_share > 0).map((r, i) => (
          <span key={i} style={{ flexGrow: r.keeps_share, ...splitTone(r.keeps_share / top) }}
            title={`${r.step}: ${big(r.keeps)} (${pctOf(r.keeps_share)})`}>
            {r.keeps_share > 0.1 ? `${r.step} ${pctOf(r.keeps_share)}` : ""}
          </span>
        ))}
      </div>
      <div className="nj-cut-legend">
        {rows.map((r, i) => (
          <span key={i} className={r.keeps_share < 0 ? "down" : ""}><b className="num">{pctOf(r.keeps_share)}</b> {r.step} <span className="muted num">{big(r.keeps)}</span></span>
        ))}
      </div>
    </div>
  );
}

// ── the best way in: one block right under "where each naira goes" ─────────────────────────────────────────
const WAY_TITLES = new Set(["The best way in", "What would reopen it"]);
const MONEY_AT = /^(about )?([−-])?₦([\d,]+(?:\.\d+)?)(k|M|bn|tn)?/;
const SCALE = { k: 1e3, M: 1e6, bn: 1e9, tn: 1e12 };

// a step's short lead ("What it is", "Start-up ₦4.27M") and its kind: a numbered step, a go rule or a stop rule
function stepOf(text) {
  const t = text.replace(/^\d+\.\s+/, "");
  const kind = /^Go\b/.test(t) ? "go" : /^Stop\b/.test(t) ? "stop" : /^Ruled out\b/.test(t) ? "out" : "step";
  if (kind !== "step") return { kind, lead: "", rest: t };
  const c = t.indexOf(": ");
  if (c > 0 && c <= 70) return { kind, lead: t.slice(0, c), rest: t.slice(c + 2) };
  const d = t.indexOf(". ");
  if (d > 0 && d <= 60) return { kind, lead: t.slice(0, d + 1), rest: t.slice(d + 2) };
  return { kind, lead: "", rest: t };
}

// a sum line sorted into: a heading, a formula, the break-even, or a scenario with its naira result
function sumOf(line) {
  const at = line.lastIndexOf(" = ");
  if (at < 0) return { kind: "head", text: line.replace(/:$/, "") };
  const label = line.slice(0, at), val = line.slice(at + 3);
  if (/^break-even/i.test(label)) {
    if (/\[\[/.test(val)) return { kind: "formula", line, label };
    const first = label.indexOf(" = ");
    return { kind: "even", label: first < 0 ? label : label.slice(0, first), mid: first < 0 ? "" : label.slice(first + 3), val };
  }
  if (/[×+]|\[\[|₦[\d,.]+[kMbnt]*\s[−-]\s/.test(val) || /\[\[/.test(label)) return { kind: "formula", line, label };
  const m = val.match(MONEY_AT);
  const amount = m ? (m[2] ? -1 : 1) * parseFloat(m[3].replace(/,/g, "")) * (SCALE[m[4]] || 1) : null;
  return { kind: "row", label, val, amount, even: /break-even/i.test(val) };
}

function WayIn({ sec, sid, verdict }) {
  if (!sec) return null;
  const steps = sec.points.map((p) => ({ ...stepOf(p.text), refs: p.refs, reading: p.reading }));
  const sums = sec.math.map(sumOf);
  const formulaLabels = new Set(sums.filter((x) => x.kind === "formula").map((x) => x.label));
  const barred = sums.filter((x) => x.kind === "row" && x.amount != null && !formulaLabels.has(x.label));
  const top = barred.length > 1 ? Math.max(...barred.map((x) => Math.abs(x.amount))) : 0;
  let n = 0;
  return (
    <div className="nj-way">
      <div className="nj-way-top">
        <span className="nj-way-t">The best way in</span>
        {verdict?.word && <span className={`nj-way-v ${verdict.tone || ""}`}>{verdict.word}</span>}
      </div>
      <div className={`nj-way-body ${sums.length ? "" : "solo"}`}>
        <ol className="nj-way-steps">
          {steps.map((st, i) => (
            <li key={i} className={st.kind}>
              <span className="nj-way-n num">{st.kind === "step" ? pad2(++n) : st.kind === "go" ? "GO" : st.kind === "stop" ? "STOP" : "NO"}</span>
              <span className="nj-way-x">
                {st.lead && <b>{st.lead}{/[.:]$/.test(st.lead) ? "" : ":"} </b>}<span>{st.rest}</span><Refs refs={st.refs} sid={sid} />
              </span>
            </li>
          ))}
        </ol>
        {sums.length > 0 && (
          <div className="nj-way-sums">
            <span className="nj-k">The sums</span>
            {sums.map((x, i) => x.kind === "head" ? <div key={i} className="nj-way-h">{x.text}</div>
              : x.kind === "formula" ? <div key={i} className="nj-way-f"><MathLine s={x.line} /></div>
              : x.kind === "even" ? (
                <div key={i} className="nj-way-r even">
                  <span>{x.label}{x.mid && <span className="nj-way-mid"><MathLine s={x.mid} /></span>}</span>
                  <b className="num">{x.val}</b>
                </div>)
              : (
                <div key={i} className={`nj-way-r ${x.even ? "even" : ""} ${x.amount < 0 ? "neg" : ""}`}>
                  <span>{x.label}</span>
                  <b className="num">{x.val}</b>
                  {top > 0 && barred.includes(x) && (
                    <i className="nj-way-bar"><i style={{ width: `${Math.max(2, (Math.abs(x.amount) / top) * 100)}%` }} /></i>
                  )}
                </div>
              ))}
          </div>
        )}
      </div>
      {sec.after.length > 0 && (
        <div className="nj-way-after">{sec.after.map((p, j) => <p key={j}>{p.text}<Refs refs={p.refs} sid={sid} /></p>)}</div>
      )}
    </div>
  );
}

function MoneyWorks({ m, sid, way, verdict }) {
  const empty = !m.pool.length && !m.chain.length && !m.doing.length && !m.majors.length;
  const shares = m.chain.filter((r) => r.share);
  const withEach = m.chain.filter((r) => r.each);
  const eaches = new Set(withEach.map((r) => r.each.unit)).size === 1 ? withEach.map((r) => r.each.value) : [];
  const keeps = m.chain.slice(1).filter((r) => r.keeps_share != null).map((r) => r.keeps_share);
  const isTop = (r, i) => (eaches.length > 1 ? r.each?.value === Math.max(...eaches) : withEach.length > 1 ? false
    : keeps.length > 1 && i > 0 && r.keeps_share === Math.max(...keeps));
  const cols = CHAIN_COLS.filter(([k]) => m.chain.some((r) => r[k]));
  const mcols = MAJOR_COLS.filter(([k]) => m.majors.some((r) => r[k]));
  return (
    <div className="nj-block">
      <Stage n={1}>How the money works</Stage>
      {empty && <p className="nj-none nj-pad">The pool, who gets each naira and the big players: being researched.</p>}
      {m.pool.length > 0 && (
        <div className="nj-pool">
          {m.pool.map((f, i) => (
            <div key={i} className="nj-stat">
              <span className="nj-k">{f.label}</span>
              <span><Big f={f} />{f.calc && <span className="muted"> sum</span>}<Refs refs={f.refs} sid={sid} /></span>
              <span className="muted">{[f.note, f.when].filter(Boolean).join(" · ")}</span>
            </div>
          ))}
        </div>
      )}
      <Split m={m} />
      <WayIn sec={way} sid={sid} verdict={verdict} />
      {m.chain.length > 0 && (
        <>
          <div className="nj-flow" aria-label="The chain, step by step">
            {m.chain.map((r, i) => {
              const [k, f, sub] = r.each ? ["profit each", r.each, r.share != null ? `${pctOf(r.share)} of the profit` : ""]
                : r.keeps && i > 0 ? ["keeps", r.keeps, `${pctOf(r.keeps_share)} of the end price`]
                : r.price ? ["sells at", r.price, r.keeps_share != null ? `${pctOf(r.keeps_share)} of the end price` : ""]
                : r.margin ? ["margin", r.margin, ""] : ["profit each", null, ""];
              return (
                <div key={i} className={`nj-node ${isTop(r, i) ? "top" : ""}`}>
                  <span className="nj-node-l">
                    <span className="nj-node-i num">{pad2(i + 1)}</span>
                    <b className="nj-node-step">{r.step}</b>
                    <span className="muted">{r.players ? big(r.players) : r.who || "how many: not found"}</span>
                  </span>
                  <span className="nj-node-r">
                    <span className="nj-k">{k}</span>
                    <span className="nj-node-v">{f ? <Big f={f} /> : <b className="num">–</b>}</span>
                    {sub && <span className="muted num">{sub}</span>}
                  </span>
                </div>
              );
            })}
          </div>
          {shares.length > 1 && (
            <div className="nj-split" role="img" aria-label="Who keeps the chain's profit">
              {shares.map((r, i) => (
                <span key={i} style={{ flexGrow: r.share, ...splitTone(r.share / Math.max(...shares.map((x) => x.share))) }}
                  title={`${r.step}: ${pctOf(r.share)} of the chain's profit`}>
                  {r.share > 0.14 ? `${r.step} ${pctOf(r.share)}` : ""}
                </span>
              ))}
            </div>
          )}
          <div className="az-scroll"><table className="az-table nj-chain">
            <thead><tr><th>Step</th>{cols.map(([k, t]) => <th key={k} className="r">{t}</th>)}</tr></thead>
            <tbody>
              {m.chain.map((r, i) => (
                <tr key={i}>
                  <td className="nj-who"><span className="num muted">{pad2(i + 1)} </span><b>{r.step}</b>{r.who && <span className="muted az-cat">{r.who}</span>}</td>
                  {cols.map(([k]) => <td key={k} className="r"><Cell f={r[k]} sid={sid} /></td>)}
                </tr>
              ))}
            </tbody>
          </table></div>
        </>
      )}
      {m.majors.length > 0 && (
        <div className="nj-sec">
          <h3>The big players</h3>
          <div className="az-scroll nj-boxed"><table className="az-table nj-chain nj-majors">
            <thead><tr><th>Who</th>{mcols.map(([k, t]) => <th key={k} className="r">{t}</th>)}</tr></thead>
            <tbody>
              {m.majors.map((r, i) => (
                <tr key={i}>
                  <td className="nj-who"><b>{r.name}</b><Refs refs={r.refs} sid={sid} /><span className="nj-step"> {r.step}</span>
                    {r.what && <span className="muted az-cat nj-what">{r.what}</span>}</td>
                  {mcols.map(([k]) => <td key={k} className="r">{r[k] ? <Cell f={r[k]} sid={sid} /> : <span className="nj-none">–</span>}</td>)}
                </tr>
              ))}
            </tbody>
          </table></div>
        </div>
      )}
      {m.doing.length > 0 && (
        <div className="nj-sec">
          <h3>What people are doing now</h3>
          <ol className="nj-doing">{m.doing.map((p, j) => <Point key={j} p={p} sid={sid} />)}</ol>
        </div>
      )}
    </div>
  );
}

function Section({ sec, sid }) {
  const kind = sec.kind === "edge" ? "nj-edge" : sec.kind === "risk" ? "nj-risk" : "";
  return (
    <div className={`nj-sec ${kind}`}>
      <h3>{sec.title}</h3>
      {sec.points.length > 0 && <ul>{sec.points.map((p, j) => <Point key={j} p={p} sid={sid} />)}</ul>}
      {sec.math.length > 0 && <div className="nj-math">{sec.math.map((m, j) => <MathLine key={j} s={m} />)}</div>}
      {sec.after.length > 0 && <ul>{sec.after.map((p, j) => <Point key={j} p={p} sid={sid} />)}</ul>}
    </div>
  );
}

function Card({ s }) {
  const v = s.verdict || {};
  const facts = s.sections.filter((x) => !x.kind);
  const way = s.sections.find((x) => WAY_TITLES.has(x.title));
  const edges = s.sections.filter((x) => x.kind === "edge" && x !== way);
  const risks = s.sections.filter((x) => x.kind === "risk");
  return (
    <section className="panel nj-card" id="p-CARD">
      <Head code={s.code} title={s.name} meta={[["researched", s.checked_when], ["sources", s.sources.length],
        s.recheck ? ["status", <span key="r" className="down">due a recheck</span>] : null]} />
      <p className="nj-line">{s.line}</p>
      <MoneyWorks m={s.money} sid={s.id} way={way} verdict={v} />
      {facts.length > 0 && (
        <div className="nj-block">
          <Stage n={2}>What's going on</Stage>
          {facts.map((sec, i) => <Section key={i} sec={sec} sid={s.id} />)}
        </div>
      )}
      <div className="nj-block">
        <Stage n={3}>Our read</Stage>
        {v.word && (
          <div className={`nj-read ${v.tone || ""}`}>
            <b>{v.word}</b>
            <span>{v.text}</span>
          </div>
        )}
        <div className="nj-two">
          {edges.length > 0 && <div>{edges.map((sec, i) => <Section key={i} sec={sec} sid={s.id} />)}</div>}
          {risks.length > 0 && <div>{risks.map((sec, i) => <Section key={i} sec={sec} sid={s.id} />)}</div>}
        </div>
      </div>
      {s.numbers.length > 0 && (
        <div className="nj-block">
          <Stage n={4}>Numbers to watch</Stage>
          <div className="az-scroll"><table className="az-table">
            <thead><tr><th>What</th><th className="r">Latest</th><th>When</th><th>Age</th><th /></tr></thead>
            <tbody>
              {s.numbers.map((n, i) => (
                <tr key={i}>
                  <td>{n.label}</td>
                  <td className="r num"><b>{value(n)}</b></td>
                  <td className="muted">{n.when}</td>
                  <td className={n.age.old ? "down" : "muted"}>
                    <span className="nj-age"><i className={n.age.old ? "old" : ""} style={{ width: `${Math.min(100, ((n.age.days || 0) / 182) * 100)}%` }} /></span>
                    {n.age.old ? `${n.age.label}, old` : n.age.label}
                  </td>
                  <td><Refs refs={n.refs} sid={s.id} /></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        </div>
      )}
      <div className="nj-block">
        <Stage n={5}>Sources</Stage>
        <ol className="nj-sources">
          {s.sources.map((src) => (
            <li key={src.n} id={`src-${s.id}-${src.n}`}>
              <span className="nj-n num">{src.n}</span>
              <span><a href={src.url} target="_blank" rel="noreferrer">{src.title}</a>
                <span className="muted"> · {src.by} · {src.when}{src.age.days != null ? ` · ${src.age.label}` : ""}{src.via ? ` · found by ${viaName(src.via)}` : ""}</span>
                {src.age.old && <span className="down"> · old</span>}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

function Sectors({ d, sel, setSel }) {
  const [open, setOpen] = useState(false);       // phones only: the list folds into one row under the selected sector
  const at = d.sectors.findIndex((s) => s.id === sel?.id);
  return (
    <section className="panel">
      <Head code="SECT" title="Sectors" meta={[["researched", d.sectors.length], ["queued", d.planned.length]]} />
      {sel && (
        <button className={`nj-drop ${open ? "open" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open}>
          <span className="nj-idx num">{pad2(at + 1)}</span>
          <span className="nj-row-main">
            <b>{sel.name}</b>
            <span className={TONE[sel.verdict?.tone] || ""}>{sel.verdict?.word || ""}</span>
          </span>
          <span className="nj-drop-side"><span className="num">{sel.code}</span><span className="muted">{open ? "close" : `all ${d.sectors.length}`}</span>
            <i className="nj-drop-chev" aria-hidden="true">▾</i></span>
        </button>
      )}
      <div className={`nj-list ${open ? "" : "shut"}`}>
        {d.sectors.map((s, i) => (
          <button key={s.id} className={`nj-row ${sel?.id === s.id ? "on" : ""}`} onClick={() => { setSel(s.id); setOpen(false); }}
            title={i < 9 ? `Key ${i + 1}` : ""}>
            <span className="nj-idx num">{pad2(i + 1)}</span>
            <span className="nj-row-main">
              <b>{s.name}</b>
              <span className={TONE[s.verdict?.tone] || ""}>{s.verdict?.word || ""}</span>
            </span>
            <span className="nj-row-side num">{s.code}<span className="muted">{s.checked_age.label === "today" ? "today" : s.checked_age.label.replace(" old", "")}</span></span>
          </button>
        ))}
      </div>
      {d.planned.length > 0 && (
        <div className={`nj-queue ${open ? "" : "shut"}`}>
          <span className="nj-k">Queue</span>
          <ol>{d.planned.map((p, i) => <li key={p}><span className="num">{pad2(d.sectors.length + i + 1)}</span>{p}</li>)}</ol>
        </div>
      )}
    </section>
  );
}

// Every priced state on one line, cheapest to dearest, with the middle state marked
function Ladder({ rows, pick, setTile, codeOf }) {
  if (rows.length < 2) return null;
  const W = 640, pad = 22, y = 30;
  const lo = rows[0][1].value, hi = rows[rows.length - 1][1].value;
  const fresh = rows.filter(([, c]) => c.coloured);
  const mid = fresh.length >= 2 ? median(fresh.map(([, c]) => c.value)) : null;
  const x = (v) => pad + (hi === lo ? 0.5 : (v - lo) / (hi - lo)) * (W - 2 * pad);
  return (
    <svg viewBox={`0 0 ${W} 56`} className="nj-ladder" role="img" aria-label="Every priced state, cheapest to dearest">
      <line x1={pad} x2={W - pad} y1={y} y2={y} className="nj-ladder-axis" />
      {mid != null && (
        <>
          <line x1={x(mid)} x2={x(mid)} y1={y - 11} y2={y + 11} className="nj-ladder-mid" />
          <text x={Math.min(W - pad - 40, Math.max(pad + 40, x(mid)))} y={11} textAnchor="middle" className="nj-ladder-t">middle {short(mid)}</text>
        </>
      )}
      {rows.map(([st, c]) => (
        <g key={st} className="nj-ladder-pt" onClick={() => setTile(pick === st ? null : st)}>
          <circle cx={x(c.value)} cy={y} r={11} fill="transparent" />
          <circle cx={x(c.value)} cy={y} r={pick === st ? 6.5 : 4.5}
            className={`${!c.coloured ? "stale" : c.tone === "cheap" ? "cheap" : c.tone === "dear" ? "dear" : "mid"} ${pick === st ? "on" : ""}`} />
          <title>{`${st}: ${naira(c.value)}, ${c.when}`}</title>
        </g>
      ))}
      <text x={pad} y={52} className="nj-ladder-t">{codeOf(rows[0][0])} {short(lo)}</text>
      <text x={W - pad} y={52} textAnchor="end" className="nj-ladder-t">{codeOf(rows[rows.length - 1][0])} {short(hi)}</text>
    </svg>
  );
}

function StateMap({ d, item, setItem }) {
  const it = d.items.find((x) => x.id === item) || d.items[0];
  const byLevel = (it && d.prices[it.id]) || {};
  const levels = d.levels.filter((l) => byLevel[l]);
  const [level, setLevel] = useState(null);
  const [tile, setTile] = useState(null);
  const lv = levels.includes(level) ? level : [...levels].sort((a, b) => Object.keys(byLevel[b]).length - Object.keys(byLevel[a]).length)[0];
  const cells = (lv && byLevel[lv]) || {};
  const rows = Object.entries(cells).sort((a, b) => a[1].value - b[1].value);
  const pickState = tile && cells[tile] ? tile : null;
  const codeOf = (n) => d.states.find((s) => s.name === n)?.code || n;
  const cols = 8, nRows = Math.max(...d.states.map((s) => s.row)) + 1;
  return (
    <section className="panel" id="p-MAP">
      <Head code="MAP" title="Prices by state" meta={[it ? ["unit", `a ${it.show}`] : null, ["priced", `${rows.length} of 37`],
        ["key", <span key="k"><span className="up">■</span> cheaper <span className="down">■</span> dearer</span>]]}>
        <span className="nj-ctrl">
          {d.items.length > 1 && <Seg value={it?.id} set={(k) => { setItem(k); setTile(null); }} opts={d.items.map((x) => [x.id, x.name])} />}
          {levels.length > 1 && <Seg value={lv} set={(k) => { setLevel(k); setTile(null); }} opts={levels.map((l) => [l, l])} />}
        </span>
      </Head>
      <div className="nj-mapwrap">
        <div className="nj-map" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridTemplateRows: `repeat(${nRows}, auto)` }}>
          {d.states.map((s) => {
            const c = cells[s.name];
            const a = c?.coloured ? Math.min(1, Math.abs(c.vs_median) / 0.3) : 0;
            const bg = c?.tone === "cheap" ? `rgba(47,196,147,${0.1 + 0.4 * a})` : c?.tone === "dear" ? `rgba(224,84,94,${0.1 + 0.4 * a})` : undefined;
            return (
              <button key={s.code} className={`nj-tile ${c ? "has" : ""} ${c && !c.coloured ? "stale" : ""} ${pickState === s.name ? "on" : ""} ${c?.tone || ""}`}
                style={{ gridRow: s.row + 1, gridColumn: s.col + 1, background: bg }} title={s.name}
                onClick={() => setTile(c && pickState !== s.name ? s.name : null)} disabled={!c}>
                <span className="nj-code-t">{s.code}</span>
                {c && <span className="nj-px num">{short(c.value)}</span>}
              </button>
            );
          })}
        </div>
        <div className="nj-side">
          <Ladder rows={rows} pick={pickState} setTile={setTile} codeOf={codeOf} />
          {pickState ? (() => {
            const c = cells[pickState];
            return (
              <div className="nj-pick">
                <div className="nj-pick-top">
                  <span className="nj-k">{pickState} · {lv} price</span>
                  <b className="num">{naira(c.value)}</b>
                  <span className="muted">a {it.show}
                    {c.n > 1 ? `, the middle of ${c.n} reports (${naira(c.low)} to ${naira(c.high)})` : c.low != null ? ` (${naira(c.low)} to ${naira(c.high)})` : ""}
                    {c.coloured && c.vs_median != null ? <span className={c.tone === "cheap" ? "up" : c.tone === "dear" ? "down" : ""}> · {pct(c.vs_median)} vs the middle state</span> : null}</span>
                </div>
                <ul className="nj-reports">
                  {c.reports.map((r, i) => (
                    <li key={i}>
                      <b className="num">{r.low != null ? `${naira(r.low)} to ${naira(r.high)}` : naira(r.value)}</b>
                      {r.market ? ` · ${r.market}` : ""}{r.note ? ` · ${r.note}` : ""}
                      <span className="muted"> · {r.when} · {r.type === "CLAIM" ? "one person's word" : r.type === "FACT" ? "reported" : ""}{r.via ? ` · found by ${viaName(r.via)}` : ""} · </span>
                      <a href={r.source.url} target="_blank" rel="noreferrer">{r.source.by}</a>
                    </li>
                  ))}
                </ul>
                <button className="nj-back" onClick={() => setTile(null)}>‹ All states</button>
              </div>
            );
          })() : rows.length ? (
            <div className="az-scroll"><table className="az-table">
              <thead><tr><th>State</th><th className="r">Price</th><th className="r">Vs middle</th><th className="r">Range</th><th>Latest</th><th>Source</th></tr></thead>
              <tbody>
                {rows.map(([st, c]) => (
                  <tr key={st} onClick={() => setTile(st)} className="nj-click">
                    <td className={c.tone === "cheap" ? "up" : c.tone === "dear" ? "down" : ""}>{st}{c.market && c.market !== st ? <span className="muted az-cat">{c.market}</span> : null}</td>
                    <td className="r num"><b>{naira(c.value)}</b></td>
                    <td className={`r num ${c.tone === "cheap" ? "up" : c.tone === "dear" ? "down" : "muted"}`}>{c.coloured && c.vs_median != null ? pct(c.vs_median) : ""}</td>
                    <td className="r num muted">{c.low != null ? `${short(c.low)}–${short(c.high)}` : ""}</td>
                    <td className="muted">{c.when}</td>
                    <td>{c.n > 1 ? <span className="muted">{c.n} reports</span> : <a href={c.source.url} target="_blank" rel="noreferrer">{c.source.by.split(" (")[0]}</a>}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          ) : <p className="nj-none nj-pad">No prices for this item yet.</p>}
        </div>
      </div>
    </section>
  );
}

function Gaps({ d, setItem }) {
  const top = Math.max(...d.gaps.map((g) => g.gap), 0);
  return (
    <section className="panel">
      <Head code="GAPS" title="Biggest gaps between states" meta={[["items", d.gaps.length], ["rule", "same month, same level"]]} />
      {d.gaps.length ? (
        <div className="az-scroll"><table className="az-table">
          <thead><tr><th>Item</th><th>Month</th><th>Cheapest</th><th className="r">Price</th><th>Dearest</th><th className="r">Price</th><th className="r">Gap</th><th className="nj-gapcol" /><th className="r">States</th></tr></thead>
          <tbody>
            {d.gaps.map((g) => (
              <tr key={`${g.item}-${g.level}`} className="nj-click" onClick={() => { setItem(g.item); document.getElementById("p-MAP")?.scrollIntoView({ behavior: "smooth" }); }}>
                <td><b>{g.name}</b><span className="muted az-cat">{g.level} price, a {g.show}</span></td>
                <td className="muted">{g.month}</td>
                <td className="up">{g.cheap.state}</td><td className="r num">{naira(g.cheap.value)}</td>
                <td className="down">{g.dear.state}</td><td className="r num">{naira(g.dear.value)}</td>
                <td className="r num"><b>{pct(g.gap)}</b></td>
                <td className="nj-gapcol"><span className="nj-gapbar"><i style={{ width: `${top ? (g.gap / top) * 100 : 0}%` }} /></span></td>
                <td className="r num muted">{g.states}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      ) : <p className="nj-none nj-pad">No item has prices from two states in the same month yet.</p>}
    </section>
  );
}

function Status({ d }) {
  const all = Object.values(d.prices).flatMap((lv) => Object.values(lv).flatMap((cells) => Object.entries(cells)));
  const reports = all.flatMap(([, c]) => c.reports);
  const states = new Set(all.map(([st]) => st)).size;
  const urls = new Set([...reports.map((r) => r.source.url), ...d.sectors.flatMap((s) => s.sources.map((x) => x.url))]).size;
  const newest = reports.reduce((a, r) => (r.date > (a?.date || "") ? r : a), null);
  return (
    <footer className="term-status nj-status">
      <span className="good"><i />Research</span>
      <span><b>{d.sectors.length}</b> sectors</span>
      <span><b>{d.planned.length}</b> queued</span>
      <span><b>{reports.length}</b> price reports</span>
      <span><b>{states}</b> of 37 states</span>
      <span><b>{urls}</b> sources</span>
      {newest && <span>newest price <b>{newest.when}</b></span>}
      {!d.public && <span className={d.problems.length ? "bad" : "good"}><i />{d.problems.length ? `${d.problems.length} checks to fix` : "checks clean"}</span>}
    </footer>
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
  // keys 1 to 9 pick a sector
  useEffect(() => {
    const onKey = (e) => {
      if (!d || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.ctrlKey || e.metaKey || e.altKey) return;
      const n = Number(e.key);
      if (n >= 1 && n <= d.sectors.length) pick(d.sectors[n - 1].id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const mapItem = item || sel?.items?.[0] || d?.items[0]?.id;
  return (
    <div className="app term az nj">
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
        <>
          <div className="term-grid">
            <div className="tw-4 term-col"><Sectors d={d} sel={sel} setSel={pick} /></div>
            <div className="tw-8">{sel ? <Card s={sel} /> : <section className="panel"><p className="nj-none nj-pad">No sector researched yet.</p></section>}</div>
            <div className="term-wide"><StateMap d={d} item={mapItem} setItem={setItem} /></div>
            <div className="term-wide"><Gaps d={d} setItem={setItem} /></div>
            {!d.public && d.problems.length > 0 && (
              <section className="panel term-wide">
                <Head code="CHK" title="Research checks" meta={[["to fix", d.problems.length]]} />
                <ul className="nj-problems">{d.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
              </section>
            )}
          </div>
          <Status d={d} />
        </>
      )}
    </div>
  );
}
