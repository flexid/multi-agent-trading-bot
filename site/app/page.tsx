"use client";
import { useEffect, useRef, useState } from "react";
import { DetailOverlay, EquityChart } from "./charts";
import { closedAt, cls, loadLive, loadSnapshot, monthYear, num, pct, tick, useTickers, type Live, type Snapshot } from "./snapshot";

/** "long" in green, "short" in red, everywhere they appear. */
function Side({ d }: { d: string }) {
  const k = d.toLowerCase();
  return k === "long" || k === "short" ? <span className={k}>{d}</span> : <>{d}</>;
}

type Closed = Snapshot["closed_trades"][number];

const allPaper = (rows: { paper: boolean }[]) => rows.length > 0 && rows.every((r) => r.paper);

function ClosedTable({ rows, tagRows }: { rows: Closed[]; tagRows?: boolean }) {
  return (
    <div className="scroll-x"><table className="trades"><thead><tr><th>asset</th><th>side</th><th>entry</th><th>exit</th><th>lev</th><th>price</th><th>margin</th><th>held</th><th>closed</th><th></th></tr></thead><tbody>
      {rows.map((t, i) => <tr key={i}><td>{tick(t.cashtag)}{tagRows && t.paper && <span className="badge">paper</span>}</td><td><Side d={t.direction} /></td><td className="mono">{num(t.entry)}</td><td className="mono">{num(t.exit)}</td><td>{t.leverage}x</td><td className={cls(t.price_pct)}>{pct(t.price_pct)}</td><td className={cls(t.margin_pct)}>{pct(t.margin_pct)}</td><td>{t.holding}</td><td title={`${t.closed_at.slice(0, 16).replace("T", " ")} UTC`}>{closedAt(t.closed_at)}</td><td>{t.x_url && <a href={t.x_url}>thread</a>}</td></tr>)}
    </tbody></table></div>
  );
}

/** Every closed trade in an overlay, rendered 40 at a time as you scroll. */
function AllTrades({ rows, onClose }: { rows: Closed[]; onClose: () => void }) {
  const [shown, setShown] = useState(40);
  const sentinel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = prev; };
  }, [onClose]);
  useEffect(() => {
    const el = sentinel.current;
    if (!el) return;
    const io = new IntersectionObserver((es) => { if (es[0].isIntersecting) setShown((n) => Math.min(rows.length, n + 40)); });
    io.observe(el);
    return () => io.disconnect();
  }, [rows.length]);
  return (
    <div className="overlay" role="dialog" aria-modal="true" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="overlay-panel">
        <div className="overlay-head"><h2>All closed trades ({rows.length}){allPaper(rows) && <span className="badge right">paper</span>}</h2><button className="close" onClick={onClose} aria-label="close">✕</button></div>
        <ClosedTable rows={rows.slice(0, shown)} tagRows={!allPaper(rows)} />
        {shown < rows.length && <div ref={sentinel} className="muted small" style={{ padding: 12 }}>loading more…</div>}
      </div>
    </div>
  );
}

export default function Page() {
  const [s, setS] = useState<Snapshot | null | undefined>(undefined);
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const [best, setBest] = useState<"wins" | "losses">("wins");
  useEffect(() => { loadSnapshot().then(setS); const t = setInterval(() => loadSnapshot().then(setS), 300000); return () => clearInterval(t); }, []);
  const [live, setLive] = useState<Live | null>(null);
  const ticks = useTickers(((live?.open_trades ?? s?.open_trades) ?? []).map((t) => t.symbol ?? "").filter(Boolean));
  useEffect(() => {
    const pull = () => {
      if (document.hidden) return;
      loadLive().then((l) => {
        if (!l) return;
        setLive(l);
        // a trade opened or closed: the backend rebuilt the snapshot, fetch it now
        if (l.snapshot_at) setS((cur) => { if (cur && Date.parse(l.snapshot_at!) > Date.parse(cur.generated_at)) loadSnapshot(String(Date.parse(l.snapshot_at!))).then((n) => n && setS(n)); return cur; });
      });
    };
    pull(); const t = setInterval(pull, 15000); return () => clearInterval(t);
  }, []);
  if (s === undefined) return <p className="muted">Loading…</p>;
  if (s === null) return <p className="muted">No data right now. The bot pushes a snapshot every five minutes; this one hasn&apos;t arrived.</p>;
  const p = s.performance, st = s.stats;
  // The live feed is newer than the five-minute snapshot whenever the backend is up.
  const openBase = live && Date.parse(live.generated_at) > Date.parse(s.generated_at) ? live.open_trades : s.open_trades;
  // by the second: the browser's own price stream for the open symbols, net of both fees
  const openTrades = openBase.map((t) => {
    const px = t.symbol ? ticks[t.symbol] : undefined;
    if (!px || !t.entry) return t;
    const move = (px / t.entry - 1) * (t.direction.toLowerCase() === "long" ? 1 : -1);
    return { ...t, price: px, unrealized_price_pct: Math.round(move * 10000) / 100, unrealized_margin_pct: Math.round((move * t.leverage * 100 - (t.fees_margin_pct ?? 0)) * 100) / 100 };
  });
  return (
    <>
      <h1><span className={`badge ${s.mode === "live" ? "neon" : ""}`}>{s.mode}</span>{!s.heartbeat_ok && <span className="badge">stale</span>}</h1>
      <p className="muted">A bot trading its own bag on Bybit, six assets in one book, <Side d="long" /> and <Side d="short" />. Every trade goes to <a href={`https://x.com/${s.handle}`}>@{s.handle}</a> after it fills. Paper trades are labelled paper. Updated {new Date(s.generated_at).toUTCString().slice(5, 22)} UTC.</p>
      <h2>{s.record_note ? `Performance ${s.record_note.replace(/^record /, "")}` : `Performance since ${monthYear(p.since)}`}</h2>
      <div className="row">
        <div className="tile"><div className="k">dorkbot</div><div className={`v ${cls(p.bot_pct)}`}>{pct(p.bot_pct, 2)}</div></div>
        <div className="tile"><div className="k">BTC buy &amp; hold</div><div className={`v ${cls(p.btc_hold_pct)}`}>{pct(p.btc_hold_pct, 2)}</div></div>
        <div className="tile"><div className="k">equal-weight basket</div><div className={`v ${cls(p.basket_pct)}`}>{pct(p.basket_pct, 2)}</div></div>
        <div className="tile"><div className="k">max drawdown</div><div className="v down">{pct(p.drawdown_pct, 2)}</div></div>
      </div>
      <EquityChart s={s} onExpand={() => setOpen(true)} />
      {open && <DetailOverlay s={s} onClose={() => setOpen(false)} />}
      {(s.sleeves ?? []).length > 0 && (
        <>
          <h2>Sleeves</h2>
          <div className="row">
            {s.sleeves.map((sl) => (
              <div key={sl.name} className="tile">
                <div className="k">{sl.name} · {Math.round(sl.capital_fraction * 100)}% of capital</div>
                <div className={`v ${cls(sl.pct)}`}>{pct(sl.pct, 2)}</div>
                <div className="muted small">{sl.cashtags.map(tick).join(" · ")} · {sl.trades} trades, {sl.wins} won</div>
              </div>
            ))}
          </div>
        </>
      )}
      <h2>Stats</h2>
      <div className="row">
        <div className="tile"><div className="k">trades</div><div className="v">{st.trades}</div></div>
        <div className="tile"><div className="k">win rate</div><div className="v">{st.win_rate_pct == null ? "–" : `${st.win_rate_pct}%`}</div></div>
        <div className="tile"><div className="k">profit factor</div><div className={`v ${st.profit_factor == null ? "" : st.profit_factor >= 1 ? "up" : "down"}`}>{st.profit_factor ?? "–"}</div></div>
        <div className="tile"><div className="k">avg holding</div><div className="v">{st.avg_holding ?? "–"}</div></div>
      </div>
      <section className="panel">
      <h2>Open trades{allPaper(openTrades) && <span className="badge right">paper</span>}</h2>
      {openTrades.length === 0 ? <p className="muted">Nothing open right now.</p> : (
        <div className="scroll-x"><table className="trades"><thead><tr><th>asset</th><th>side</th><th>entry</th><th>lev</th><th>stop</th><th>target</th><th>in trade</th><th>now</th><th>price</th><th>margin</th></tr></thead><tbody>
          {openTrades.map((t, i) => <tr key={i}><td>{tick(t.cashtag)}{!allPaper(openTrades) && t.paper && <span className="badge">paper</span>}</td><td><Side d={t.direction} /></td><td className="mono">{num(t.entry)}</td><td>{t.leverage}x</td><td className="mono">{num(t.stop)}</td><td className="mono">{num(t.target)}</td><td>{t.time_in_trade}</td><td className="mono">{t.price == null ? "–" : num(t.price)}</td><td className={cls(t.unrealized_price_pct)}>{pct(t.unrealized_price_pct)}</td><td className={cls(t.unrealized_margin_pct)}>{pct(t.unrealized_margin_pct)}</td></tr>)}
        </tbody></table></div>
      )}
      </section>
      <section className="panel">
      <h2>Closed trades <span className="muted small">last {Math.min(10, s.closed_trades.length)} of {s.closed_trades.length}</span>{allPaper(s.closed_trades) && <span className="badge right">paper</span>}</h2>
      {s.closed_trades.length === 0 ? <p className="muted">No closed trades yet.</p> : (
        <>
          {s.closed_trades.length >= 5 && (<>
            <div className="best-toggle"><span className="toggle"><button className={best === "wins" ? "on" : ""} onClick={() => setBest("wins")}>top 5 wins</button><button className={best === "losses" ? "on" : ""} onClick={() => setBest("losses")}>top 5 losses</button></span></div>
            <div className="best">
              {(() => {
                // only real wins under "wins" and real losses under "losses": with two winners
                // the list is two long, it is not padded with losing trades
                const rows = [...s.closed_trades]
                  .filter((t) => (best === "wins" ? t.margin_pct > 0 : t.margin_pct < 0))
                  .sort((a, b) => (best === "wins" ? b.margin_pct - a.margin_pct : a.margin_pct - b.margin_pct))
                  .slice(0, 5);
                if (rows.length === 0) return <span className="muted small">{best === "wins" ? "no winning trades yet" : "no losing trades yet"}</span>;
                return rows.map((t, i) => (
                  <span key={i} className={`badge ${best === "wins" ? "neon" : "down"}`}>{tick(t.cashtag)} <Side d={t.direction} /> {pct(t.margin_pct)}{!allPaper(s.closed_trades) && t.paper ? " · paper" : ""}</span>
                ));
              })()}
            </div>
          </>)}
          <ClosedTable rows={s.closed_trades.slice(0, 10)} tagRows={!allPaper(s.closed_trades)} />
          {s.closed_trades.length > 10 && <button className="more" onClick={() => setAll(true)}>show all {s.closed_trades.length} trades</button>}
          {all && <AllTrades rows={s.closed_trades} onClose={() => setAll(false)} />}
        </>
      )}
      </section>
    </>
  );
}
