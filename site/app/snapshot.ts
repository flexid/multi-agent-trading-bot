import { useEffect, useState } from "react";
export type Snapshot = {
  generated_at: string; record_note?: string | null; mode: "shadow" | "live"; handle: string; heartbeat_ok: boolean;
  performance: { since: string; bot_pct: number; btc_hold_pct: number; basket_pct: number; drawdown_pct: number; equity_curve: number[][]; equity_recent: number[][]; btc_curve: number[][]; basket_curve: number[][] };
  stats: { trades: number; win_rate_pct: number | null; profit_factor: number | null; avg_holding: string | null };
  open_trades: { asset: string; cashtag: string; direction: string; entry: number; leverage: number; stop: number; target: number; time_in_trade: string; unrealized_price_pct: number; unrealized_margin_pct: number; paper: boolean; price?: number | null; symbol?: string | null; fees_margin_pct?: number | null }[];
  closed_trades: { asset: string; cashtag: string; direction: string; entry: number; exit: number; leverage: number; price_pct: number; margin_pct: number; holding: string; opened_at: string; closed_at: string; x_url: string | null; paper: boolean }[];
  assets: { asset: string; cashtag: string; agents: { agent: string; score: number; confidence: number; valid: boolean; reasons: string[] }[]; pm_claude: string | null; pm_gpt: string | null; pm_grok?: string | null; consensus: string; consensus_score: number | null; formula_score: number | null; reason: string; macro_regime: string | null; coupling: number | null; macro_tradfi: number | null; macro_native: number | null }[];
  leaderboard: { name: string; kind: string; ic_1d: number | null; sample: number }[];
  by_asset: { asset: string; cashtag: string; trades: number; wins: number; pct: number }[];
  history: { ts: string; scores: Record<string, number | null>; directions: Record<string, string> }[];
  crew: { id: string; name: string; role: string; blurb: string }[];
  sleeves: { name: string; assets: string[]; cashtags: string[]; capital_fraction: number; pct: number; trades: number; wins: number }[];
};

export const SNAPSHOT_URL = process.env.NEXT_PUBLIC_SNAPSHOT_URL ?? "/data/snapshot.json";

// `key` busts the edge cache: the live feed passes the new snapshot's time so a trade that
// just closed shows at once instead of after the one-minute cache.
export async function loadSnapshot(key?: string): Promise<Snapshot | null> {
  try {
    const r = await fetch(`${SNAPSHOT_URL}?t=${key ?? Math.floor(Date.now() / 60000)}`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as Snapshot) : null;
  } catch {
    return null;
  }
}

export type Live = { generated_at: string; mode: string; open_trades: Snapshot["open_trades"]; snapshot_at?: string | null };
export const LIVE_URL = SNAPSHOT_URL.replace(/snapshot\.json$/, "live.json");

// The fast feed: open trades with the price now, refreshed by the backend every 15 seconds.
export async function loadLive(): Promise<Live | null> {
  try {
    const r = await fetch(`${LIVE_URL}?t=${Math.floor(Date.now() / 5000)}`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as Live) : null;
  } catch {
    return null;
  }
}

export const pct = (x: number | null | undefined, d = 1) => (x == null ? "–" : `${x > 0 ? "+" : ""}${x.toFixed(d)}%`);
export const cls = (x: number | null | undefined) => (x == null ? "" : x >= 0 ? "up" : "down");
// Two decimals, except below $1 where at least four significant digits are kept (PEPE at
// 0.000008123 must not print as 0.00).
export const num = (x: number) => {
  if (Math.abs(x) >= 1) return x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (x === 0) return "0.00";
  const digits = Math.max(2, 3 - Math.floor(Math.log10(Math.abs(x))));  // 4 significant digits
  return x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: Math.min(digits, 12) });
};

export async function shareUrl(): Promise<string> {
  // WhatsApp and X cache link previews per URL, so the share link carries the current
  // content hash of the preview image; a new hash means a fresh preview.
  try {
    const r = await fetch(`${SNAPSHOT_URL.replace(/snapshot\.json$/, "og-latest.json")}?t=${Math.floor(Date.now() / 60000)}`, { cache: "no-store" });
    const j = r.ok ? ((await r.json()) as { stamp?: string }) : {};
    return `https://dorkbot.dev/?s=${j.stamp ?? Date.now().toString(36)}`;
  } catch {
    return `https://dorkbot.dev/?s=${Date.now().toString(36)}`;
  }
}

export const tick = (cashtag: string) => cashtag.replace(/^\$/, "");  // tickers without the dollar sign on the site (owner, 2026-10-09)

/** When a trade closed, in Brussels time: "30 Nov, 23:14". The year only once it is not this one. */
export const closedAt = (iso: string) => {
  const d = new Date(iso);
  const year = d.getUTCFullYear() === new Date().getUTCFullYear() ? {} : { year: "2-digit" as const };
  return d.toLocaleString("en-GB", { day: "numeric", month: "short", ...year, hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Europe/Brussels" });
};
export const closedDay = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "Europe/Brussels" });  // "30 Nov"

export const monthYear = (iso: string) => new Date(iso).toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });  // "October 2026"

/** Bybit's public spot ticker stream for the open symbols: a price per tick, from the browser,
    so the open-trades table moves by the second. The backend's figures stay the record. */
export function useTickers(symbols: string[]): Record<string, number> {
  const [prices, setPrices] = useState<Record<string, number>>({});
  const key = symbols.slice().sort().join(",");
  useEffect(() => {
    if (!key || typeof WebSocket === "undefined") return;
    let ws: WebSocket | null = null;
    let closed = false;
    let ping: ReturnType<typeof setInterval> | null = null;
    const open = () => {
      ws = new WebSocket("wss://stream.bybit.com/v5/public/spot");
      ws.onopen = () => { ws?.send(JSON.stringify({ op: "subscribe", args: key.split(",").map((s) => `tickers.${s}`) })); ping = setInterval(() => ws?.send(JSON.stringify({ op: "ping" })), 20000); };
      ws.onmessage = (e) => { try { const m = JSON.parse(e.data); const d = m?.data; if (d?.symbol && d?.lastPrice) setPrices((p) => ({ ...p, [d.symbol]: Number(d.lastPrice) })); } catch {} };
      ws.onclose = () => { if (ping) clearInterval(ping); if (!closed) setTimeout(open, 3000); };
    };
    open();
    return () => { closed = true; if (ping) clearInterval(ping); ws?.close(); };
  }, [key]);
  return prices;
}
