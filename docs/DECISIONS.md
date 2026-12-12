# Decision log

Newest first. One entry per decision: what was decided, why, and what it rules out.

## 2026-10-09 · M9 fixes: exits, backup stop, all-cost P&L, capital ramp, tuning, pilot, feed (owner)

Seven owner instructions after the M9 review. What the owner set is in SPEC §7.7, §9, §10 and §11; the choices below were mine.

- **Exits are IOC limits, not market orders.** 1% beyond the touch read at send time, at most five sends per call, and the executor calls again every pass until flat. Why: a spot market buy on Bybit is sized in quote coin by default, and a limit caps the damage on an empty book; the retry gets the rest. Rules out: a resting exit that the market can run away from.
- **A position is closed only when it is flat.** Partial exit fills accumulate on the row (`exit_filled_qty`, `exit_value`, `exit_fee`) and are booked once, at their average. Before this, an exit the venue refused was booked as closed at the quote. After three unfinished passes the owner gets an email.
- **An exit whose reply was lost is settled before anything else is sent.** The gateway remembers the `orderLinkId` and reads it back first, so a retry cannot sell twice. This memory is per process: after a restart in the middle of an unknown exit it is gone. Network failures now surface as `BybitTransportError` instead of escaping the gateway.
- **Backup stop: conditional `StopOrder`, market, no leverage.** `StopOrder` does not reserve the coins, so the bot's own exit can still use them. Without leverage a stale trigger can only fail; it cannot borrow and open a position. The executor cancels the backup before its own exit and does not send that exit while the cancel is unconfirmed: two sell orders for one position is the failure to avoid. Moving it is cancel-then-place, so there is never more than one resting; if the new one does not land, the position is without a backup until the next pass. When the plan carries no ATR, the stop distance stands in for it. An exchange-triggered fill is detected every full pass, booked as a stop, and emailed.
- **"All costs" is one function** (`app/costs.py`): LLM spend from `llm_calls`, X reads at $0.005 and posts at $0.015, server at $24 a month pro rata. USD costs are set against USDT P&L one for one. Shadow-mode costs include the second-provider runs, so the go-live test is stricter than live will be. Profit factor stays a per-trade figure.
- **Capital ramp "within limits"** means no drawdown pause and no emergency brake since the step began. `risk_state.capital_fraction` holds the step; `live_start_fraction` is the first one.
- **Tuning windows are 14 days**, matching the tuning interval; the ranking still uses the 90-day IC. An IC ≤ 0 without two negative windows leaves the weight unchanged, also when the ranking would have lowered it. Because every step still shrinks halfway toward equal weights, no weight reaches zero any more; SPEC §10's "weight goes to 0" now reads "is cut step by step".
- **Pilot runs beside the paper tracks.** Each position row carries its own mode and that picks the gateway, so a paper row can never reach the exchange. Before this, pilot mode stopped the paper tracks (pausing the shadow record) and would have sent real close orders for open paper positions.
- **WebSocket feed** on `orderbook.1.<symbol>`, default on, with the REST ticker as fallback when a quote is older than 10 s. Exits are checked every second on pushed quotes; controls, entries and accounting stay on the 10-second pass. `price_feed = "ws"` is a go-live criterion.

## 2026-10-09 · M9: the bot flips itself to live; pilot is a separate mode

`risk_state.mode` is set to live by the nightly go-live check when every §10 criterion holds, including the owner's 4-weeks-AND-100-trades rule and a passed live self-test; `live_allowed` in config is the owner's single switch and is one of the criteria, not a trigger. The executor decides its mode on start and each restart from that state. The pilot (`[pilot] enabled`) is a third mode with its own ledger (id 3) and `positions.mode = "pilot"`, so pilot fills, slippage and borrow behaviour are measured without touching the shadow statistics. Backups are nightly `pg_dump` files kept 14 days and mirrored to R2 once credentials exist.

## 2026-10-09 · M8: server-rendered admin, Cloudflare Tunnel, SSH-only firewall

The admin is FastAPI with Jinja templates rather than a separate Next.js app: one container, no build step, nothing the owner needs beyond a browser; a Next.js front can replace the templates later without touching auth or the data layer. The admin never gets the trading secrets: it runs from `.env.admin`, an allow-listed subset of `.env`, and a test enforces the list. Public exposure goes through a Cloudflare Tunnel (outbound only), so the droplet's firewall allows SSH and nothing else; SPEC §12's "443 only from Cloudflare ranges" is satisfied by having no 443 at all. Shadow posts' marker words and the site footer's "bot"/"nfa" are the only whitelist exceptions, and only in site mode.

## 2026-10-09 · Go-live after 4 weeks and 100 primary trades; execution pilot; post voice (owner)

- Shadow mode lasts at least 4 weeks AND until at least 100 trades have closed on the primary paper track, whichever comes later (previously 6 weeks). The other §10 criteria are unchanged. After the first 4 weeks the bot reports monthly running costs (LLM, X, server); the admin's cost page (M8b) carries it.
- After M9 an execution pilot runs 185 USDT (what the subaccount holds; spec said 200) at 1x on the real Bybit gateway to test fills, slippage and borrowing. Pilot trades are stored with `mode = "pilot"`, tracked separately, and never count toward go-live.
- Shadow posts carry a random test-mode marker ("dorking...", "just dorking", "still dorking around") instead of a "Paper:" prefix; `templates.enforce_marker` adds it to every shadow post and strips it from every live post, and the poster blocks a post whose marker state does not match its mode. The site keeps the shadow badge.
- X posts: normal capitalization, plain and direct; dry humour when natural. Supersedes "lowercase, nonchalant" in SPEC §11. Dry-run posts (shadow with `post_in_shadow = false`) are templates only, so no model spend on posts nobody sees.
- `dorkbot [HOURS]` zsh function on the owner's Mac runs `app.report` over SSH on the server: primary-track trades in the window, day and total P&L, LLM and X cost today.

## 2026-10-09 · M6 owner briefing: six execution rules

1. One PM flat and the other directional is no trade; the "partial" path (1x, no borrowing) from the M4 entry below is removed. Disagreement never trades; only conviction < 0.5 still means 1x without borrowing.
2. `capital_max_usdt = 10000` (renamed from `capital_max_usdc`): the paper equity in shadow mode. Live starts at `live_start_fraction = 0.10` of it and never sizes beyond the subaccount's actual equity.
3. Shadow runs two tracks. The primary (paper ledger 1, `positions.track = "primary"`) follows live rules: the leverage ceiling from `risk_state` (2x at the start, ramping per §8). The comparison track (ledger 2, `"max"`) uses `leverage_max`. Go-live criteria (M9) read the primary only.
4. Liquidation price follows Bybit's cross-margin rule per position: the coin side is haircut by its collateral ratio (from `/v5/spot-margin-trade/data`, stored every 15 minutes as `COLLATERAL_<coin>` alongside `BORROW_<coin>`), the liability carries the maintenance margin rate. The rate itself is not exposed by the API; `[risk] maintenance_margin_rate = 0.03` is the documented spot-margin figure and is confirmed in the live self-test (M9). Replaces the 1/L − 5% approximation in both the leverage buffer and the simulator.
5. Order books are stored at 200 levels with `depth_truncated` set when the snapshot ends inside ±2%. The risk engine records a `depth_truncated` flag on every plan sized from such a book and treats the depth as a lower bound.
6. `tests/test_executor_failures.py` covers partial fill, rejected order, feed drop during an active stop, restart mid-trade, failed borrow, gap through a stop and exchange unreachable, through a scripted order gateway against a dedicated `bot_test` database.

## 2026-10-09 · M5: shorts at 1x still borrow; Fear & Greed extreme caps leverage at 2x

A short on spot margin is always a borrow of the base coin, so the "no borrowing" rule (PMs disagree or conviction < 0.5) blocks every short, including at 1x, while a long at 1x proceeds without borrowing. The owner's Fear & Greed briefing asked for a risk flag for the leverage agent; it is implemented as a 2x cap when the index is above 80 or below 20, the same tier as a scheduled event. Shadow mode uses `leverage_max` as the ceiling so the full caps table gets exercised; the live ramp (2x → 5x → 10x) lives in `risk_state.leverage_ceiling` for M9.
Rules out: a short "without leverage" slipping past the disagreement rule.

## 2026-10-09 · Crypto-native macro inputs: Fear & Greed weighted 0.25, dominance 0 (owner briefing)

Owner briefing: add Fear & Greed (alternative.me, daily since 2018) and BTC dominance (CoinGecko `/global` every 15 min, plus ETHBTC/SOLBTC candles as a backtestable proxy) to the macro agent as crypto-native inputs; split the macro output into a tradfi part × coupling and a native part not scaled by coupling; log both; backtest before weighting; show both on the public agents page.
Backtest (`python -m app.backtest_native`, daily bars, ~998 per asset, 2024-01 to 2026-10):
- Fear & Greed (contrarian at extremes >80 / <20): IC within ±0.02 at 1 and 3 days; hit rate on the extreme readings 59% BTC, 61% SPX6900, 50–55% elsewhere at 3 days; quintile spreads mixed (BTC −0.36%, SPX6900 +1.32%). A weak caution signal. Weight 0.25 of the native part, plus the "fear & greed extreme" risk flag for the leverage agent.
- Dominance proxy (ETHBTC 7-day change, inverted; rising dominance = +BTC, −alts, ×1.5 SPX6900): IC within ±0.04 and quintile spreads zero to negative on every asset (SOL −0.76%, SPX6900 −0.77% at 3 days). Weight 0 (`[agents.macro] dominance_weight`), logged every cycle in `agent_outputs.components`. Re-run the backtest when 60 days of real CoinGecko dominance exist.
Rules out: the dominance tilt moving a score before it earns it.

## 2026-10-09 · M4: one PM flat is "partial", not "no trade"

SPEC §7 says opposite directions mean no trade and §8 caps "PMs disagree" at 1x without borrowing. Long-versus-flat is treated as that disagreement: the directional PM's proposal proceeds with conviction capped below 0.5, so the risk engine applies the 1x rule. Long-versus-short stays a hard no. Consensus geometry (entry zone, stop, target, hold time) is the conviction-weighted mean of the two proposals when they agree, with conviction equal to the lower of the two.
Rules out: trading on a single PM at leverage.

## 2026-10-09 · M4: alternate-provider PMs run every cycle in shadow mode

Both PMs also run on the swapped providers (`[models.shadow_alt]`) and their proposals are stored with `variant = "alt"`. They never influence the decision; M9's tuning compares them. Cost about $0.17 per cycle.

## 2026-10-09 · M3 agents: model reads data, code scores

- Polymarket: the model only maps markets to (asset, threshold, direction) once a day; scoring is the implied median plus the 24h shift in code. Gamma `tag_id=21` (crypto) and `102000` (macro) with pagination; `tag_slug` is ignored by the API.
- Macro: the model returns regime, confidence and 48h event risk from z-scored JSON; coupling and the per-asset score are code. Gold from Bybit `XAUUSDT` (Stooq blocks scripts), stablecoin supply from DefiLlama, FOMC/CPI/jobs dates in `app/data/calendar_2026.toml`, ETF flows deferred (no free API).
- X: half of each cycle's read allowance to curated accounts, half to search; labels are a schema; aggregation shrinks toward a neutral prior and halves one-sided crowds.
- Chart patterns: disagreement between the code and vision tracks is penalized harder than a missing vision read (quarter vs half of the code score), so the vision model can only add conviction, never carry a trade alone.
- Shadow-mode provider swap is a config table (`[models.shadow_alt]`), not code per agent.

## 2026-10-09 · M8 split into a public site and a private admin (owner)

SPEC §12 is replaced. M8a is a static public site at dorkbot.dev (Cloudflare Pages) fed by a sanitized JSON snapshot pushed every 5 minutes; it shows performance, trades (after their X post), agent scores and a leaderboard, never amounts, balances, costs, IDs, keys, logs or raw X text. The snapshot is built from a pydantic whitelist and the X poster's number whitelist, with a test that fails on any forbidden field. M8b is a private admin at admin.dorkbot.dev served from dorkbot behind Cloudflare (443 from Cloudflare ranges only, SSH key only, no Tailscale): single user, argon2 password plus TOTP (re-asked for kill switch, resume and parameter changes), lockout, strict cookies, CSRF, email on new-IP login, parameter changes and kill-switch actions. The admin container holds no Bybit key; it writes requests to the database and the executor applies them within hard code bounds.
Config: `[site]` with the domains and `snapshot_interval_minutes = 5`. Open for M8b: the email provider for the alerts. Rules out: a dashboard reachable on the server without Cloudflare in front; any admin process holding trading secrets.

## 2026-10-09 · M2 indicators agent: rules fixed, no tuning on the backtest

The indicator rules (EMA stack scaled by ADX, MACD histogram over ATR, RSI momentum with contrarian extremes, OBV confirmation, funding crowding, OI confirmation; weights 0.30/0.20/0.15/0.15/0.10/0.10) are fixed in `app/agents/indicators.py` and were not tuned on the backtest. The backtest over the last 180 days of 4h bars shows no edge (IC ≈ 0, hit rate 42–50%). That is reported, not fixed: tuning rules on the same window would be curve-fitting, and SPEC §10 already handles a worthless agent by driving its weight to 0 during shadow mode. The harness exists so the question gets re-asked on new data every two weeks (SPEC §7 weight tuning).
Rules out: changing indicator rules without a fresh out-of-sample window to judge them on.

## 2026-10-09 · Candle backfill: 1,000 bars per pair and interval

While a (symbol, interval) has fewer than 1,000 stored bars the fetch asks Bybit for 1,000 (its maximum) instead of 200. That gives EMA 200 warm-up and a 160-day 4h backtest without a separate backfill tool. Upserts are chunked at 2,000 rows (Postgres bind-parameter limit).

## 2026-10-09 · Server: DigitalOcean droplet `dorkbot`, 164.90.211.109 (owner)

The bot will run on a DigitalOcean droplet named `dorkbot` in FRA1 (Frankfurt) with fixed IP 164.90.211.109; the owner's local SSH key is on it, so deployment runs from the owner's machine over SSH. Deployment is part of M6. The current Bybit OAuth key cannot be IP-bound; a web-created key bound to this IP replaces it before go-live.

## 2026-10-09 · M1 data layer: sources and storage

- **Macro from FRED only for now:** DGS2, DGS10, DTWEXBGS (broad dollar), VIXCLS, SP500, NASDAQCOM, hourly, 60-day window upserted. Gold is no longer on FRED; gold, the economic calendar, spot ETF flows and stablecoin supply are chosen in M3 with the macro agent that consumes them.
- **Polymarket:** top 100 markets by 24-hour volume every 15 minutes (Gamma caps a page at 100), metadata upserted, prices appended. The market `question` is stored because the dashboard and the daily asset-mapping prompt need it; it is untrusted text and never reaches the PMs.
- **Candles:** 15m, 1h, 4h, 1D, 200 bars per fetch, closed bars only, upserted on (symbol, interval, open_time). Order books: top 25 levels plus ±2% depth per snapshot, appended.
- **Freshness:** `data_sources.last_success_at` per source; `is_fresh()` with the 30-minute limit from SPEC §6. A failed fetch keeps the last success and increments `consecutive_errors`.
- **Sync SQLAlchemy with psycopg 3**, APScheduler 3 on asyncio. Volume is tiny; async DB adds nothing.
- **X reads are not scheduled in M1.** They are billed per post and belong to the X agent (M3), which decides what to read within the daily budget.

## 2026-10-09 · No Telegram (owner)

Telegram is dropped completely: no alerts, no daily report, no kill-switch command, no `app/notify/`. The dashboard is the only place the bot reports, and it carries the kill switch and the emergency-brake notice.
Rules out: push notifications. An emergency brake is only seen when the owner opens the dashboard.

## 2026-10-09 · Quote coin is USDT (owner)

All five assets trade against USDT: `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `SPXUSDT`. Supersedes the USDC entry below. `alt_quote = "USDC"` remains for comparison in the self-test only.
Why: on Bybit global only the USDT pairs of BNB and SPX6900 have margin and usable liquidity. Cost: taker fee 0.10% instead of 0.05%.

## 2026-10-09 · M0: self-test results go to a JSON file

`make selftest` prints its results and can write them to `logs/selftest.json`. Postgres logging starts with the schema in M1.

## 2026-10-09 · Quote coin stays USDC until the owner chooses

`[exchange] quote = "USDC"` as in the spec. The self-test also measures the USDT pairs (`alt_quote`), because on Bybit global `BNBUSDC` and `SPXUSDC` have no margin and almost no liquidity while the USDT pairs have both. See `docs/M0_REPORT.md`.
Why not switched: the quote coin decides which stablecoin the owner funds. Rules out: nothing yet; the bot trades only `quote`.

## 2026-10-09 · `make selftest-live` is exempt from `live_allowed`

The live self-test is gated by `--live --confirm yes` only. It sends one post-only limit buy at the minimum size, 10% below the bid, and cancels it.
Why: SPEC §10 makes this self-test a precondition for going live, so it cannot depend on `live_allowed`. Rules out: any other order path outside the executor. A `BybitClient` refuses order calls unless built with `allow_orders=True`.

## 2026-10-09 · Own thin Bybit client instead of `pybit`

`app/execution/bybit_client.py`: async httpx, HMAC signing per the V5 docs, pydantic models with `Decimal`, category fixed to `spot`.
Why: `pybit` is synchronous, returns untyped dicts and floats, and exposes every product. Rules out: derivatives calls by construction.

## 2026-10-09 · Host is `api.bybit.com` (owner)

The API key was created on Bybit global; `api.bybit.eu` rejects it. The owner switched `BYBIT_BASE_URL` to `https://api.bybit.com` during M0. This supersedes "Bybit EU" in the entry below and in SPEC §3 as far as the host goes.
The product scope does not change: spot and spot margin only, no perpetuals, even though the global platform offers them.

## 2026-10-08 · LLMs advise, code decides

Taken before the build. Five analysis agents and two LLM portfolio managers (Claude Fable 5.1 and GPT-5.6 Sol) only produce scored, schema-validated proposals. A deterministic risk engine decides, and a separate executor is the only component that touches orders.
Why: model output can be wrong, late or manipulated through untrusted input (X posts). Rules out: any tool access for models to the exchange.

## 2026-10-08 · Bybit EU, spot and spot margin only

The owner is an EEA resident, so the account sits with Bybit EU (MiCA licence): spot plus spot margin up to 10x, cross margin only. No perpetuals, no TradFi products. Shorts only through borrowing on spot margin, where a pair allows it.
Why: regulatory scope of Bybit EU. Rules out: perps, funding-rate strategies, index products.

## 2026-10-08 · SPX means SPX6900

The fifth asset is the SPX6900 memecoin (`SPXUSDC`), not the S&P 500. Its listing on Bybit EU is verified in M0; if it is missing, the bot trades the other four and keeps SPX6900 on the dashboard only. Hard leverage cap 3x because of thin books and high volatility.

## 2026-10-08 · Fully autonomous, forward-tested

No human review or approval. The owner sets parameters once and flips `live_allowed` once; going live happens automatically after at least 6 weeks of shadow mode that meets SPEC §10. The single human touchpoint is the emergency brake.
Why: owner requirement. Backtests with LLMs in the loop suffer look-ahead, so the forward test is the real validation.

## 2026-10-08 · Trades posted to X as @decentradork

Every fill is posted in casual, human language: cashtag, entry, leverage, stop, target on open; exit, % result and holding time on close. Never amounts. Claude writes, GPT audits, code whitelists the numbers.

## 2026-10-09 · A self-test kill closes real positions only

The live self-test's kill request (`source = live_selftest`) closes live and pilot positions and freezes the executor, but leaves the paper tracks' positions open. An admin kill still closes everything.
Why: the first full self-test closed all eight shadow positions four hours into the experiment. The shadow book is a running forward test; the self-test only needs to prove the kill path on the exchange. The eight positions closed with reason `kill` on 2026-10-09 15:19 UTC stay in the data as-is.

## 2026-10-09 · Spot-margin borrows are repaid explicitly

After a cover, the gateway calls `POST /v5/account/quick-repayment` for the base coin. Bybit UTA keeps the liability open after the coin is bought back; it settles on its own only later.

## 2026-10-09 · Polymarket: parser first, model second, every 15 minutes

Polymarket's crypto questions come from a handful of templates ("Will the price of Bitcoin be above $84,000 on October 9?", "Will Solana dip to $100 October 5-11?", "Bitcoin Up or Down - October 9, 4AM ET"). A regex parser maps them; the model only gets questions that mention one of our assets in a form the parser does not know. Mapping runs every 15 minutes right after the fetch, and at startup. Markets are fetched per Gamma event so ladders arrive whole; 5- and 15-minute Up/Down markets are not stored. Hourly, 4-hour and daily Up/Down markets add a momentum component (weight 0.25 next to shift 0.5 and level 0.25).
Why: the first day ran with zero mapped markets. The daily 02:30 UTC mapper never fired because the stack started after it, and every asset reported "no coverage" without saying why. The parser removes the model from the critical path and costs nothing.

## 2026-10-09 · Leverage caps editable up to 20x (SPX6900 10x)

The admin's parameter bounds allow `leverage_max` up to 20 and `leverage_max_spx6900` up to 10; the defaults in `config.toml` stay 10 and 3. Owner instruction. The other caps still apply on top: the leverage agent's liquidation-distance and depth rules, the live ramp (2x → 5x → 10x), the 2x cap after a drawdown pause, and what Bybit will actually lend per pair (the gateway sizes the borrow from `instruments-info` and the margin terms, so a 20x setting on a pair Bybit lends 10x on fills at what the exchange allows).

## 2026-10-09 · SPX6900 leans on X: per-asset weights and mention volume

Owner: for SPX6900, community sentiment and the volume of attention on X matter most. Three changes: (1) `[agents.weights_by_asset]` in config overrides the tuned weights per asset, renormalized over the valid agents; SPX6900 gets x_sentiment 0.40 and polymarket 0 (no markets on it). (2) The X agent counts mentions per asset every cycle with the counts endpoint (one request per asset, no post text, series `XMENTIONS_<asset>` in macro_observations) and scales its confidence by attention: twice the usual volume lifts it, half lowers it, SPX6900 twice as strongly; a spike (≥ 2×) or fade (≤ 0.5×) is a risk flag the PMs see. Direction still comes from sentiment only. (3) The PM prompt (v2) says to weigh x_sentiment first for SPX6900. @spx6900 joined the curated accounts. The per-asset ticker searches ($BTC, $ETH, $SOL, $BNB, $SPX/SPX6900) that already ran every cycle stay as they are.

## 2026-10-09 · HTTP/3 off for the zone (admin 403 from connection pooling)

The owner's browser got a bare "403 Forbidden / cloudflare" on admin.dorkbot.dev while incognito worked and a browser restart fixed it. Reproduced: a connection whose SNI is a Cloudflare Pages/R2 host (dorkbot.dev, www, data) reused for `Host: admin.dorkbot.dev` gets that 403 at the edge; the same reuse from a plain zone host (mail) works. HTTP/3 is switched off for the zone so browsers no longer pool the public site and the admin on one QUIC connection. If it recurs, the structural fix is to stop mixing Pages custom domains and tunnel hosts on one zone: serve the site as a Worker with static assets (plain zone host) or give the admin its own certificate (Advanced Certificate Manager).

## 2026-10-09 · Weekly improvement memo, emailed

Every Monday 06:00 UTC `app/memo.py` computes the week's facts in code (cycles and cost, trades per track, pilot-vs-paper slippage, agent/model leaderboard, weights, risk hits, posts, failed fetches, Polymarket coverage, X mention volume) and asks the memo model (`models.memo`, Opus) for three to six proposals, each tied to quoted numbers, with risk and effort. The memo is written to `logs/` and emailed through Resend. It never changes anything: the owner reviews it and changes are applied by hand with a version bump. Why: the bot's self-adjustment is deliberately limited to weight tuning and the ramps; everything structural stays a human decision, and the owner wants that decision prepared weekly.

## 2026-10-09 · Return goal: 1% per day, net; the max track runs the leveraged variant

The owner's target is an average of 1% per day on capital, net of every cost, to be approached by tuning parameters as the evidence comes in (weekly memo). Two things follow. (1) The weekly memo frames proposals against that goal and says plainly what the numbers support; the hard risk rules stay. (2) The **max** shadow track now runs the leveraged variant of the strategy: `trading.risk_per_trade_max` (default 2.5%, admin-editable 0.1–5%) sizes its positions instead of the primary's `risk_per_trade` (0.5%), so the paper record shows, side by side, the safe version that go-live is judged on and the "real 5x" version the goal needs. Primary sizing is unchanged.

## 2026-10-09 · Go-live starts a fresh ledger; the shadow ledgers freeze

In live mode the executor runs one track, `live`, on ledger 4, created on the first live tick with starting capital = the subaccount's real equity (latest account snapshot); `risk_state.starting_capital` is set to the same number so "% against starting capital" means real money. The paper tracks (primary, max) keep running beside live as the control group, on the same decisions, so the record shows live fills against the paper version at the live rules and against the leveraged version (`risk_per_trade_max`); that comparison is the evidence for stepping live risk up toward the owner's goal. Only the live track is posted to X and shown on the public site once live. The public site, the go-live checker, the report and the memo read `primary` before go-live and `live` after; shadow trades keep their paper badge on the site. Why: before this the live trades would have been booked onto the 10,000 USDT paper ledger, mixing simulated and real history and sizing day-loss and brake rules against paper numbers.

## 2026-10-09 · Leverage capped at 10x everywhere

Bybit spot margin lends up to 10x; the 20x admin bound only ever affected the paper max track. Owner: cap everything at 10x. `leverage_max = 10`, `leverage_max_spx6900 = 10`, admin bounds 1–10 for both.

## 2026-10-09 · The inverse track (for fun)

A fourth paper track, `inverse` (ledger 5), takes the opposite side of every primary decision with the stop and target mirrored around the entry, at the primary's size. Owner's idea, "just for fun"; it is also a clean control: if the bot has no edge, primary and inverse should look alike after costs; if it has the reverse of one, inverse wins. Never posted, never on the public site, shown on the admin's paper ledgers and in the memo.

## 2026-10-10 · PMs: Fable vs Astra; price table from third-party trackers

`pm_2` is `gpt-6-astra` (was GPT-5.6 Sol); the shadow-alt twin of `pm_1` is Astra too, so the leaderboard scores Fable and Astra in both seats. Astra passed a structured smoke call through `app/llm` (2.3 s). The `[llm.pricing]` rows for the GPT models come from third-party trackers (Astra $10/$50, Sol $5/$30, Terra $2/$12, Luna $0.20/$1.20 per 1M tokens), not from openai.com; the cost tiles are estimates until the owner confirms the published rates.

## 2026-10-10 · Stops against stop hunts: buffer, soft/hard stop, wick-outs (owner briefing)

1. The risk engine moves a PM's stop clear of levels: round numbers on a 1-2-5 grid of ~1.5% of price and the swing lows/highs of the last 48 hourly candles within ±8% of spot. A stop within `stop_buffer_atr` (0.5 ATR, in `risk_state`) of such a level moves beyond it by that buffer, repeated if it lands on the next level, never further than 3 ATR from the entry. Logged as a `stop_buffer` rule hit.
2. Every trade has two stops: the placed one is the **soft** stop and fires on a 15-minute candle close beyond it (the executor keeps the last mid before each 15-minute boundary as that candle's close); the **hard** stop sits `hard_stop_atr` (1 ATR) further and fires on touch. Position size is set by the hard stop, so a touch loses at most `risk_per_trade`. The exchange-side backup stop sits 0.5 ATR beyond the hard stop. Positions opened before this change have no hard stop and keep the old touch behaviour.
3. A stopped-out trade (`stop` or `stop_hard`) is checked once its planned holding window has ended: if the 15-minute candles after the stop-out reached the original target, it is a wick-out. The nightly go-live job classifies them; the admin shows stopped / wick-outs / rate per asset; the fortnightly tuning moves the buffer one 0.25 step up when the rate is above 40% and down when below 15%, within 0.25–1.5 ATR, with at least 20 stopped trades.

## 2026-10-10 · Hard stop at 0.75 ATR; hard-stop statistic

Senior-trader review of the stop-hunt changes: keep them; the hard stop goes from 1.0 to 0.75 ATR beyond the soft stop (less size penalty, most of the protection), set in `risk_state.hard_stop_atr`. The Stops panel also counts hard-stop exits per asset and how far past the soft stop they filled, so the gap can be judged in a fortnight. Owner: "don't be too careful".

## 2026-10-10 · Suppressed triggers are logged with the move that followed

When the 2/day cap blocks a trigger, the reason is logged (`suppressed_triggers`, once per hour per reason) with the asset's spot; an hourly job fills the price move 4 h and 1 d later. Shown on the decision log and summarized in the memo. Logging only: `check()` still returns None under the cap, the cap and the trigger thresholds are unchanged, and nothing reads the log for decisions. Owner: evaluate after the shadow period whether more triggered cycles are worth their cost.

## 2026-10-10 · Correlation-aware exposure cap (owner briefing)

Each asset gets a 30-day beta to BTC from daily returns (BTC = 1, 1 when fewer than ten matching days). Per track, net beta exposure = Σ sign × notional × beta over open positions; the risk engine caps it at `trading.net_beta_exposure_max` × equity (1.5 to start, admin-editable 0.5–5): a trade that adds to the net direction is sized into the room left, one against it is uncapped. Exposure (gross and net) is now computed per track, which also fixes the gross cap having counted every track's positions together. Betas and the per-track exposure are logged on the cycle row and shown on the admin overview ("Correlated exposure") and in the decision log header.

## 2026-10-10 · Logic v2: universe BTC, ETH, SOL, XRP, DOGE; depth-based leverage cap

Owner briefing. Verified first on Bybit: XRPUSDT and DOGEUSDT are Trading, UTA spot margin on, borrowable (max borrow 5.4 M XRP / 7 M DOGE at ~0.0063%/h), 24 h turnover 29.5 M / 6.4 M USDT (BNB: 1.8 M). Changes, as one logic version bump (`app/version.py`, stored on every cycle): assets BTC, ETH, SOL, XRP, DOGE; cashtags $XRP and $DOGE; Polymarket parser and mapper know XRP/Ripple and Dogecoin; X search and mention queries added; DOGE gets the memecoin treatment that SPX6900 had (count weight, attention swing, `weights_by_asset` x_sentiment 0.30, a PM note); the macro dominance tilt covers XRP (−1.0) and DOGE (−1.5). The SPX6900 leverage cap is replaced by a depth-based cap per asset: leverage such that capital_share × equity × L stays within `depth_cap` of the ±2% book, rounded down to a half, never below 1. Open BNB and SPX6900 positions (paper, and the pilot's BNB) are managed to their close: the executor quotes every symbol with an open position, not only the configured ones. History backfilled with `python -m app.data.backfill XRPUSDT DOGEUSDT`. The correlation-aware exposure cap ships in the same version.

## 2026-10-10 · Orak v3 (logic v3): distribution from range buckets, horizon weights, 4h shift

From the used-markets report: BTC's read was 55% driven by a market resolving the same afternoon, range-bucket events (a full histogram of the day's close) were thrown away, and the $1,000 volume cutoff dropped most of the ladder's tails and most of XRP/DOGE. Changes: (1) the "price on a date" buckets become cumulative P(≥ low edge) ladder points per date (three liquid buckets minimum); (2) the volume cutoff is $200 and volume weighting does the rest; (3) ladder points are weighted by horizon, daily/weekly/monthly 0.3/0.4/0.3 renormalized over the horizons present, volume-weighted within each; (4) the shift blends the 24h move (0.6) with a 4h move (0.4, 5 pp = ±1); (5) markets beyond 60 days are not scored but the two busiest appear as "long horizon" evidence lines for the PMs. Owner: "go".

## 2026-10-10 · Logic v4: two sleeves, frozen until the 4-week review (owner briefing)

Verified on Bybit first: PEPEUSDT, HBARUSDT, PUMPUSDT, SPXUSDT and ENAUSDT all trade with UTA spot margin and are borrowable (ENA passed, so NEAR is not used); SPX is the thinnest (0.7 M USDT/24 h, 21.6 k SPX max borrow). The book is split into **bluechips** (BTC, ETH, SOL, XRP, DOGE; 70% of capital; risk 1%, leverage ramp to 10x, the existing logic) and **alts** (PEPE, HBAR, PUMP, SPX6900, ENA; 30%; risk 0.5%, 3x, depth-based caps, Polymarket weight 0, X and chart weights 0.30 each, Sonnet for chart vision). Each sleeve has its own account view (its share of starting capital plus its realized and unrealized P&L), its own exposure cap, its own day-loss stop (locks only that sleeve until 00:00 UTC) and its own go-live evaluation (`risk_state.sleeve_modes`; the process goes live when the first sleeve does, the other keeps trading on paper). The beta-weighted cap applies per sleeve and across both together (`net_beta_total_max`). Betas now come from 4-hour returns over 30 days; the admin shows a 30/90-day beta, downside-beta and correlation table for all ten assets. LLM and X costs are reported per sleeve (calls tagged with an asset) plus a shared bucket (PM calls, account reads). The X search terms and cashtags, the Polymarket parser and the macro dominance tilt cover the five alts. BNB stays out. **The decision logic is frozen until the 4-week review on 2026-11-07**: the memo keeps proposing, nothing is applied before then.

## 2026-10-10 · Logic v5: Djaf, the catalyst agent (TypeSafe Jev) for the alt sleeve (owner briefing)

Alt sleeve only; bluechips unchanged. The Polymarket agent's weight in the alt sleeve (already 0) goes to a new **catalysts** agent, crew name Djaf. Sources: the official project accounts (pepecoineth, hedera, pumpfun, spx6900, ethena) and alt-news accounts (DefiLlama, Tokenomist_ai, cryptorank_io, Bybit_Official) on X, read every cycle within `catalysts.reads_per_cycle_max` of the daily X budget; Bybit announcements (public `/v5/announcements/index`, listings, delistings, maintenance, news) every 15 minutes; and the token-unlock calendar from **DefiLlama's public emissions datasets** (`defillama-datasets.llama.fi/emissions/<slug>`, free; the `api.llama.fi/emissions` endpoint went behind the paid plan) hourly, for ENA, PUMP and HBAR (PEPE and SPX6900 are fully circulating). Only text that names a sleeve asset reaches the classifier. **Jev classifies** each text event (asset as a Choice with a "none" option, type, direction, materiality as the probability of a > 3% move within 48 h); unlocks are structured, so code labels them (type unlock, bearish, materiality = share of supply released / 2%). **Code scores**: a decayed sum of sign × materiality × type weight, half-lives per type (12–48 h), unlocks ramping over the week before and fading three days after; events with materiality below 0.2 or an asset probability below 0.6 do not count. Jev also labels the alt sleeve's X posts (`[sleeves.alts].models.x_sentiment = "jev-latest"`; five questions per post, credibility as a four-level Score). Jev calls go through `app.llm.judge`: model from config, 20 s timeout, one retry, fail closed, logged to `llm_calls` as provider `typesafe` with tokens, cost ($0.042 per million input tokens, output free) and latency; the question set is versioned in `app/agents/jev_questions.py`. The key is `JEV_API_KEY`, scheduler and executor only (the admin env whitelist excludes it). **Shadow**: while the process is not live, claude-sonnet-5-5 labels the same events (`catalyst_events.shadow`) and posts (`x_post_labels`), the sleeve readings are also scored from its labels as variant `alt`, and the admin shows agreement and the IC of both plus Jev's cost and latency. Smoke test before wiring: one real call, 315 ms, 805 input tokens, $0.00003. The owner asked for this after the v4 freeze; it is a logic bump (v5) for the alt sleeve, the review date 2026-11-07 stands.


## 2026-10-10 · X search allowance: a third to accounts, the rest to search, rotating asset order

Found on the first v5 cycle: with ten assets, the per-cycle X allowance (90 reads, half to the curated accounts) was spent on the first four assets in config order, so the alts were never searched and their sentiment stayed empty. The accounts now get a third, search two thirds, and the asset order rotates by cycle slot so a short allowance reaches a different first asset each cycle. A fetch-allocation fix, not a decision-logic change.

## 2026-10-10 · Optima, the read-only cost and execution adviser (crew member 15, owner briefing)

Every Monday at 05:30 UTC, before Coach's memo, Optima computes in code: cost versus value per agent and per model this month (LLM cost, IC over 90 days, IC per dollar), the main labeller against its shadow (Jev vs Sonnet) and the PM seats against their alt variants; execution quality over the last 30 days per mode and sleeve (planned versus actual entry in basis points from the decision's plan, missed post-only and borrow-failed entries, fee drag as basis points of notional and as a share of gross P&L, depth usage as notional over the ±2% book at entry, real fills versus the simulator); and the month-end API spend forecast (month to date plus the last week's daily rate times the days left) against `budget.api_usd_per_month`. claude-opus-5-5 (`models.optima`) turns the facts into a validated `OptimaReport` (findings with area, severity and quoted evidence; proposals with the exact change, expected effect, cost delta and who decides: owner, review or none). The run is stored in `optima_runs`; a failed or invalid answer stores the facts with the error. Optima never changes config, models or code. Coach's memo gets Optima's report as its own section and the brief lists Optima's proposals as a separate checklist (memo prompt v4: do not repeat them). Admin only: the overview shows the latest run; the public site only gets Optima in the crew, never a cost. No logic version bump: nothing in the decision path changed.

## 2026-10-10 · Djaf: the project's own account counts less (owner)

The first catalyst rows were mostly the project accounts promoting their own coin. In the scoring (code only): an event from the asset's official account (`[catalysts.official]`, handle → asset) counts half when bullish and in full when bearish or neutral (self-reported bad news is the best source); its "partnership" and "other" posts need materiality ≥ 0.4 instead of 0.2; and only the two strongest events per account (or per other source) count in a window, so posting more does not score more. Owner: "go", with the review date unchanged.

## 2026-10-10 · A cut-off PM answer no longer fails the cycle; PM output room doubled

Cycle 14 failed: Fable in the alt seat hit the 4,000-token output limit, its JSON ended mid-string, and the SDK raised pydantic's ValidationError, which is not the LLM layer's error and escaped the per-seat fail-closed path. Now both providers turn parse failures and a `max_tokens` / incomplete stop into `LLMError` (one retry, then no proposals from that seat, logged as a failed call), `ask_pm` also catches validation errors as a second net, and `llm.max_output_tokens` goes from 4,000 to 8,000 (ten assets of proposals with reasons; the main Fable seat used 3,792). A single seat failing means no trade from that PM, never a failed cycle.


## 2026-10-10 · The curated X accounts are read through a ticker-filtered search; their news feeds Djaf (owner)

Found: the account reader walked the list from the top until its per-cycle allowance ran out, so 8 of the owner's 63 accounts were ever read, and three of Djaf's four news accounts never. Now X does the filtering: five search queries of the form `(from:a OR from:b ...) (BTC OR $BTC OR bitcoin ...) -is:retweet` cover all 67 third-party handles (the owner's list plus DefiLlama, Tokenomist_ai, cryptorank_io, Bybit_Official) within the 512-character query limit, with a since-marker so a post is billed once. Bare PUMP, SPX and ENA are not search terms (a word, an index, a fragment): only the cashtag or the project name. Timelines remain only for the five projects' own accounts. The posts feed Ears for all ten coins. For the alts, a third-party post that names a sleeve asset also becomes a catalyst event for Djaf at full weight (no extra reads); a third party's event of type "other" never counts, since an opinion is sentiment, not a catalyst. Djaf runs after Ears in the cycle so it sees the posts of the same cycle. Owner: "go", review date unchanged.

## 2026-10-10 · Server usage on the admin's System page, from DigitalOcean monitoring (owner)

The scheduler reads the droplet's monitoring metrics from the DigitalOcean API every 5 minutes (`[server] droplet_id`, token `DO_ACCESS_TOKEN`) and stores one row per sample in `server_metrics` (CPU busy % from the cumulative per-mode counters, memory used from `memory_available`, root-disk used, load 1/5/15, public bandwidth), kept 14 days. The admin's System page shows the latest sample, the hour's average, the 24-hour peak and a small chart per measure, amber and red above fixed thresholds. The token stays with the scheduler: the admin container reads the database only, and its env whitelist excludes the token (tested). First reading showed the disk at 81%, of which 58 GB was Docker build cache from a day of deploys: `scripts/deploy.sh` now prunes the build cache down to 4 GB after every build.

## 2026-10-10 · A charts-first score is logged beside the real one (owner; no logic change)

Owner: "show me the charts, I'll tell you the news"; X is full of shilling and made him wait too long as a trader. Rather than cut X's weight without evidence during the freeze, every cycle now stores `decisions.charts_first_score` beside `formula_score`: the same weighted formula, but X sentiment counts only when it points the same way as the charts (tape and chart patterns), nothing X-derived counts when the charts are flat, a bullish catalyst needs bullish charts, and a bearish catalyst still counts against a long. It decides nothing and feeds no manager. `app/decision/charts_first.py` compares the two per sleeve (how often X changed the call, IC of each, next-day return in the called direction); the admin's Readings page, Optima's facts and the memo carry it. The weight question is decided at the review on 2026-11-07 from these numbers. No logic version bump.

## 2026-10-11 · Solo calls are logged: what followed when one manager called and the other stayed flat (owner; no logic change)

Cycle 15: Fable proposed five shorts, Astra was flat on all ten; over six cycles Astra was flat in 98% of its proposals against Fable's 71%, in both seats. The two score the evidence almost alike; Astra wants confirmation before acting, and the prompt gives no number for "weak evidence". Since a trade needs both, Astra in effect vetoes, and a manager that is always flat cannot be ranked. `app/decision/solo_calls.py` now reports, over the main seats of the two seated models: solo calls per caller, the move in the called direction after 4 hours and a day (before costs), the share that went the caller's way, the agreed calls as a baseline, and each model's flat share. Shown on the admin's Readings page, in Optima's facts and in the memo. Whether to put the bar in code or change the second model is decided at the review on 2026-11-07. No logic version bump.

## 2026-10-11 · The managers' exact input is stored per cycle; a dump tool

Asked what Astra is sent: the evidence pack was not stored, only its length. Each cycle now keeps the exact pack both managers receive in `cycles.evidence_pack` (it holds labels and code-made summaries, never raw X text), the decision log shows it in a fold-out, and `python -m app.decision.pm_dump [cycle]` prints the system prompt, the user message and the logged calls; for cycles before this date it rebuilds the pack from the stored readings and says which figures are from today's candles. Found while reading it: the pack's `open_position` is always null and `day_pnl_pct` always 0, although the prompt says the managers see any open position. Left as is under the freeze and listed for the review.

## 2026-10-11 · A shadow third manager (Grok 4.7) and three decision rules compared (owner; no logic change)

Owner's idea: three managers, move on two out of three. Before changing the live two-of-two rule, a third manager runs in shadow: `models.pm_3_shadow = "grok-4.7"` (xAI's flagship, $2/$6 per million tokens, through xAI's OpenAI-compatible API with a pydantic response format; key `X_AI_API_KEY`, scheduler only). It gets the same evidence pack after the cycle's decisions are stored and sized, so it can neither delay nor change a trade; its proposals are stored as seat `pm_3`, variant `shadow`. A failure is logged and ignored. `app/decision/three_seat.py` judges every decision with all three answers by three rules: two of two (live), two of three with nobody opposite (three agreeing = full size, two = half), and a fixed threshold on the two seated managers' own scores (±0.10); per rule the trades it would have opened and the move after 4 hours and a day. Shown on the admin's Readings page, in Optima's facts and the memo; the model also appears on the leaderboard. The choice between the three rules is for the review on 2026-11-07. Smoke test: one real call, schema-valid, 6.6 s, $0.003.

## 2026-10-11 · Daerm; xAI schema without numeric bounds; Pedant off the site's crew

The shadow third manager is called **Daerm** (crew id `pm_3`), shown on the site's crew as a manager that only watches; Pedant is left off the site's crew for now (`public=False`) and stays in the admin and the docs. First real run of the seat failed validation: with numeric bounds in the JSON schema, xAI's constrained decoding mangled decimals (a score of -0.04 came out as -1.04, small positives as 0, stops as 0). The provider now sends xAI the schema with the bounds removed and validates the answer against the full pydantic schema afterwards, so the bounds still hold and a breach still fails closed. Grok 4.7 takes about 47 s at low and 115 s at medium reasoning effort on the managers' input; it runs at the bot's "medium" like the other two, with its own timeout (`llm.timeout_s_by_provider = { xai = 240 }`). About four cents per call.

## 2026-10-11 · Logic v6: three managers, two of three decide (owner, during the freeze)

Owner: "I want it for real." Dork (Astra) was flat in 96% of its proposals and, with two seats, held a veto: nothing had opened since cycle 9. Daerm (Grok 4.7, `models.pm_3`) takes a third seat. All three are asked in parallel with the same evidence pack. **Rule:** a trade needs at least two managers calling the same direction and nobody calling the opposite one. Everyone who answered agrees → agreement `agree`, full size. Two agree and the third is flat → `majority`: the risk engine halves the risk per trade (`majority_half_size` rule hit) and judges leverage and borrowing as for an agreement. One call alone → no trade; long against short → no trade. **Missing answers:** a manager that fails is left out and the other two must agree (the old rule); fewer than two answers → no trade, so one model alone never decides. The third seat has a deadline (`llm.pm_3_deadline_s`, 170 s; Grok needs 80 to 115 s at medium effort, its thinking, not the schema): past it Daerm counts as no answer. The merged plan is the conviction-weighted merge of the agreeing proposals; conviction is their minimum. `decisions.pm3_direction` stores the third call; PM prompt v6 says "one of three" and how the answers are used. The advice was to log two-of-three in shadow until the review; the owner chose to switch now. The old two-of-two outcome and a score-threshold rule stay logged beside the live rule (`app/decision/three_seat.py`) so the switch can be judged on 2026-11-07. Cost: about six cents more per cycle, and cycles take up to a minute longer.

## 2026-10-11 · Daerm runs at low reasoning effort

Measured on one evidence pack, Grok 4.7 through the API: low effort 47 to 52 s (about 3,200 reasoning tokens), medium 94 to 115 s and once over 150 s (7,400), high 182 s (14,300), xhigh 173 s (13,300). The time is the model thinking before it writes; with or without schema enforcement made no difference. Low and medium gave the same calls (one short, DOGE); high and xhigh added a second (XRP) with slightly better reward-to-risk. In the first dry run of v6 at medium, Daerm missed its 170 s deadline and the other two decided. A third seat has to arrive, so `llm.effort_by_provider = { xai = "low" }`; Fable and Astra stay at medium. Reasoning tokens are counted as output in the logged cost (about six cents per call at low).

## 2026-10-11 · Daerm at high reasoning effort (owner)

Owner's choice after the effort test: `llm.effort_by_provider = { xai = "high" }`. At high Grok 4.7 needs about three minutes on the managers' input (about 14,000 reasoning tokens, roughly twelve cents a call), so its timeout is 300 s and the third seat's deadline 320 s; a cycle now waits up to about five minutes for the third answer before the other two decide. In the test, high made one more call than low (XRP short beside DOGE) with slightly better reward-to-risk.

## 2026-10-11 · A deploy waits for a running cycle

A deploy at 02:49 UTC restarted the scheduler one minute into triggered cycle 17 and the cycle was lost; it was rerun by hand. `scripts/deploy.sh` now runs `python -m app.decision.idle` on the server after the build and before the restart: it waits (up to 15 minutes) while a cycle is running and in the 90 seconds before a scheduled one, and the deploy stops rather than interrupt.

## 2026-10-11 · Majority trades halve the margin, not the risk input; position size is already per sleeve

Fix: the half size for a two-of-three majority was applied to the risk-per-trade input, which only lowers the leverage and does nothing at 1x. It now halves the margin, like the existing half-risk rule, with the leverage worked out as for a full agreement. Checked while looking into why the paper ledger had no cash for a DOGE trade: since logic v4 a position's margin is 20% of its **sleeve's** equity, which is 14% of the book for a bluechip and 6% for an alt, so all ten assets fit at once. The five positions holding all the cash were opened on 9 October, before the sleeves, at 20% of the whole book; nothing needs changing, the cash frees as they close (by 12 October 15:20 UTC at the latest).

## 2026-10-11 · Logic v7: conviction bar for borrowing 0.5 → 0.4; Astra's prices confirmed; cached input priced

**Conviction bar (owner: "lower the bar").** A trade below the bar runs at 1x without borrowing, which rules out every short. The bar was 0.5 against the lowest conviction of the agreeing managers, and in the first two-of-three cycle both majority shorts stopped there (0.40 and 0.47). It is now 0.4 (`leverage.MIN_CONVICTION`); PM prompt v7 tells the managers what 0.4 means. **Astra's prices** are confirmed from the owner's OpenAI account: $10 input, $1 cached input, $50 output per million tokens. **Cost accounting:** `llm.pricing` takes an optional third rate for cached input, set for Astra, Grok ($0.50) and the Claude models (a tenth of input); `Usage.input_tokens` is now the whole input for every provider (the Anthropic provider adds cache reads and writes, which were not counted before), and the cached part is billed at its own rate. Cache writes are billed at the plain input rate, slightly under Anthropic's surcharge. Costs logged before today keep their old basis. The DigitalOcean token is read-only (owner) and all ten pairs are whitelisted on the Bybit key (owner; DOGE proven by a fill).

## 2026-10-11 · Deploy order when the config format changes; the idle check cannot block a fix

A new config format (three-part prices) was copied to the server before the code that reads it; the old code's idle check crashed on the config and the deploy skipped the restart, leaving the old containers with a config they could not reload for about two minutes (no errors were logged; the processes had loaded their config at start). Fixed by hand. From now on: code first, then the config, then the restart when a format changes; and the idle check exits 3 for "a cycle is running" (the deploy stops) while any other failure of the check lets the deploy proceed.

## 2026-10-11 · Daerm's deadline 320 s → 480 s

In cycle 19 Grok at high effort answered after 297 s, 23 s inside its deadline. The owner does not mind a cycle taking minutes, and a missed deadline silently turns two-of-three back into two-of-two, so the timeout is 450 s and the deadline 480 s.

## 2026-10-11 · Daerm: one try at high effort, then a quick try at low

Cycle 21 (12:02 UTC): Grok at high effort did not answer within 450 s and the cycle fell back to the other two managers; the earlier cycles took 175, 297 and 225 s. xAI itself was up. The seat now gets one try at high with a 320 s limit and, if that brings nothing, one try at low effort (`llm.pm_3_fallback_effort`, about 50 to 85 s; low and high made nearly the same calls in the effort test), all within the 480 s deadline. The decision log's manager calls show which effort answered. The first failed attempt used to vanish when the deadline cancelled it; each try is now logged as its own call.

## 2026-10-11 · What xAI's log showed; two bugs found in the pack it contained

The owner pasted xAI's console log of Daerm's failed call in cycle 21. It was logged at 12:11:08 UTC, the moment our 450 s timeout cut the connection, with an empty answer and only 2,260 reasoning tokens, where the successful calls produced 14,000 to 19,000 in three to five minutes. So the model was not thinking for long: the request was stalled or starved on xAI's side for most of the 450 s. It was billed about 4.3 cents all the same (the cost field confirms that reasoning tokens are billed as output and cached input at $0.50). The fallback added today (one try at high, then one at low) is the right remedy.

The log also contained the full evidence pack, which showed two bugs. (1) **The macro reading was invalid in most scheduled cycles**: macro data was fetched hourly at :05, cycles start at :02, so the data was 56 minutes old against a 30-minute validity limit; 80 of 140 macro readings were excluded, and it only counted when a restart had happened to refetch it. The macro fetch now runs at :25 and :55. (2) **PEPE's ATR reached the managers as 0.0**: the pack rounded the ATR to six decimals, and PEPE's is about 8e-08; it is now rounded to six significant digits. Both are fixes to what the managers were meant to see, not rule changes.

## 2026-10-11 · The decision log says why an agreed call did not trade

When the managers call a direction and nothing opens, the reason column now adds a short note. Blocked by the risk engine (`action = none`): the blocking rule in plain words, such as "conviction too low to borrow for a short" or "exposure cap is full". Approved but not opened by a ledger's executor: the executor records why per track in `decisions.exec_notes` ("out of funds", "already in a DOGE trade", "sleeve closed for the day", "rejected by the exchange: ..."), and the log shows "opened on pilot · out of funds (primary, inverse)". Decisions from before this change show the risk-rule reason, or "approved, not opened yet" where the executor's reason was not recorded.

## 2026-10-11 · The daily trade limit counts trades, not approvals

Found through the new notes in the decision log: `trades_per_day` (three per asset per day) counted decisions with an approved plan, whether or not anything opened. With the paper ledgers out of cash, three approvals without a single trade used up the day's limit for SOL, DOGE and ENA, and the extra cycle at 15:17 UTC was blocked by it. The count is now the positions actually opened today on the track being sized.

## 2026-10-11 · Posts are labelled fresh or recap (logged only)

Owner: a post such as "500M outflows last week" is labelled bearish, correctly for the text, while the market may have turned since. Every labelled post now also carries `fresh`: true for something that happened or was announced within about a day or a new forward-looking view, false for a recap of older, already known information. The Sonnet labeller gets the field in its prompt (v4), Jev a sixth question per post (question set v2). The score does **not** use it: `aggregate` is unchanged and the field never reaches the managers' evidence lines. The admin's market-sentiment table shows the recaps per asset (bullish / bearish) and "Ears, fresh only", the score without them, so the review can judge whether recaps should count less or posts should decay with age.

## 2026-10-11 · A close post replies to the opener that went out

The BTC close post of 16:06 UTC was never queued: the position had two "open" post rows (a draft blocked by the whitelist and the retry that was posted), and the lookup for the opener to reply to demanded exactly one. It now takes the latest opener that has an X id. The missing close post was queued by hand afterwards.

## 2026-10-11 · Logic v8: the day-loss stop locks only the losing direction (owner)

At 16:02 UTC the bluechip sleeve hit -2.21% for the day; its shorts were closed and the sleeve was locked until midnight, in the same cycle in which all three managers turned long on BTC. Owner: a bot is not emotional, so why a cooling-off? The stop has two halves. **Closing the sleeve at the limit** is risk control and stays: correlated positions, a view that is wrong, or a fault all argue for getting flat. **Locking the sleeve until midnight** is the half borrowed from human discipline; for a bot its real use is stopping the loop of re-entering the same losing idea every cycle. So from v8 the lock applies only to the direction(s) that lost money today (`sleeves.losing_directions`; both when that cannot be told), and trades the other way are allowed. To keep the stop from firing again on the same realized loss, an active lock re-triggers only when the sleeve loses the stop's size again beyond its level at the lock, and then locks both directions. The executor closes the positions that were open when the stop fired (`since`), not ones opened afterwards. `risk_state.day_locked_sleeves` now holds `{sleeve: {until, dirs, since, pnl_at_lock}}`; the old bare `until` string still reads as both directions. Today's bluechip lock was converted to shorts only.

## 2026-10-11 · Aggressive mode: a switch on the parameters page (owner)

Owner: a switch that pushes leverage and risk in pursuit of the 1%-a-day goal; no trade held longer than 24 hours; **no locks** while it is on ("it keeps going and pushing until liquidated"); and a trade is **always closed once it is between 1 and 2% up**. The switch is `risk_state.aggressive`, set from the admin's Parameters page behind the step-up code, audited and mailed; the profile is `[aggressive]` in config.toml and applies from the next cycle.

What it changes: risk per trade × 2.5 per sleeve (bluechips 1% → 2.5%, alts 0.5% → 1.25%); the full leverage ceiling of 10x at once instead of the 2x start ceiling (a sleeve's own cap still holds: alts 3x); exposure cap 3× equity; holding limit 24 hours, capped in code and told to the managers through the pack's `max_hold_hours` (PM prompt v8). **No locks:** the sleeve day-loss stop and its direction lock, the account day-loss stop, the drawdown pause, the automatic brake on a deep loss or on repeated pauses, half risk after a pause, the leverage cut after losing days and the limit of three trades per asset per day are all off; any existing lock is cleared. **Profit taking:** the executor closes a position (reason `take_profit`) once its net unrealized profit reaches `take_profit_equity_pct` (1%) of its ledger's equity; with a ten-second check it fills at or a little above that. *Assumption:* the "1 to 2%" is measured on the ledger's equity, the same base as the 1%-a-day goal, not on the price move or on the margin; on margin it would be a tenth of a percent of price at 10x and lose to the fees.

What still protects the account: each trade's own soft and hard stop (a plan cannot be sized without one), the liquidation guard, the exchange-side backup stop on real positions, the kill switch, and a brake set by hand or by a balance mismatch (non-negotiable 8). Hard bounds in code: risk per trade ≤ 5%, leverage ≤ 10x. Not changed: the pilot (1x at its fixed size), open positions' stops and time limits, and, once live, the go-live leverage ramp (2x, 5x, 10x). Each cycle records whether the switch was on (`cycles.aggressive`); with it off the logic is unchanged, so no logic version bump. The mode aims at the goal and does not guarantee it; without a loss lock a losing run is not stopped and a ledger can lose most of its value. The owner was told and chose it.

## 2026-10-11 · Aggressive mode's profit level is net of every cost

Owner: "1-2% net profit". The take-profit check now also subtracts the fee for closing, so the profit banked, after entry fee, exit fee and borrow interest, is at least 1% of the ledger's equity.

## 2026-10-11 · Closing positions by hand without the kill switch

Owner asked to close every open trade (18:27 UTC: SPX on three paper ledgers, BNB on the inverse ledger and the pilot's real BNB short). The kill switch would also freeze the bot, so the positions were set to `closing` with the new exit reason `manual`; the executor then closes each through its normal exit path (cancel the backup stop, exit order, repay, book the result). Only the executor places the orders.

## 2026-10-11 · The executor cancels backup stops that no position owns

After the manual close, a buy stop for 431.6 DOGE was still resting on Bybit, trigger 0.09049, for a short the sleeve stop had closed at 16:06 UTC; the position's record held no link to it. A placement had landed on the exchange while the call reported a failure, so the bot never tracked it and placed another. Had price reached the trigger it would have bought DOGE with nothing to cover. Once a minute the executor now lists its backup stops on the exchange (`bk-` links) and cancels any that no open position owns, after seeing it unowned on two rounds in a row so a stop placed that minute is not hit; each cancel is logged and mailed.

## 2026-10-11 · Aggressive mode: stops with more room

Owner: his own stops are mostly further away. In aggressive mode every stop is moved `stop_room` (1.5) times further from the middle of the entry zone before the risk engine sees the plan; the stop-hunt buffer and the hard stop are then applied as usual, and the trade is sized on the new distance, so the position is smaller and the loss at the stop is unchanged. Never more than three times further, and never past the distance at which the position would reach 1x leverage (a position cannot shrink below that, so more room there would mean a larger loss); a stop already that far away is left where it is. Context given to the owner: in this mode a winner banks about 1% of the book and a stopped bluechip trade loses about 1.75%, so it needs clearly more than six winners in ten; more room raises the share of winners and asks a larger move for the same 1%.

## 2026-10-11 · The pilot has room for every trade

The pilot followed every approved plan but sized each position at 20% of its 185 USDT, so five positions filled it and the rest were skipped as "out of funds". Its slot is now a share of the asset's sleeve, like the paper book: 14% of the pilot's capital for a bluechip (about 26 USDT) and 6% for an alt (about 11 USDT), so all ten can be open at once. Still 1x and still the pilot's own fixed capital, also in aggressive mode: its job is to test fills, slippage and borrowing with real money, not to chase the return.


## 2026-10-12 · Live actuals: open trades with the price now, every 15 seconds

Owner: the site should show the live figures from the backend, not a five-minute-old picture. Until now an open trade's result was computed from the last 15-minute candle close and published with the five-minute snapshot, so it could be twenty minutes behind.

- The executor writes its latest quote per symbol to a new `marks` table on every pass (about ten seconds), stamped with the quote's own time. Nothing decides on this table; it only feeds displays.
- "Price now" is the mid of that quote when it is at most two minutes old, else the last 15-minute close (the executor is down or the feed is stale).
- A scheduler job publishes `live.json` to R2 every `site.live_interval_seconds` (15): mode plus the open trades of the storyline track with price now and the result in price and on margin. It passes the same whitelist as the snapshot (no sizes, no amounts) and is cached for five seconds. With nothing open and nothing changed it writes at most once per five minutes.
- The site polls it every 15 seconds while the tab is visible and uses it for the open-trades table whenever it is newer than the snapshot; the table gained a "now" column. Everything else on the site stays on the five-minute snapshot.
- The admin's open-positions table shows price now, result in price and on margin, and the result in USDT before fees, for all tracks, and refreshes itself every 15 seconds.

## 2026-10-12 · Aggressive mode: the 1% is a day goal for the whole ledger

Owner: "the goal is to let the bot generate 1% net profit per day on the entire wallet." The profit rule of 2026-10-11 closed one trade once that trade alone had made 1% of the ledger's equity. With a slot of 14% of the book that needs a price move of 2.3% at 6.9x, further than most targets, so the rule almost never fired, and several trades that made 1% together were left to run.

- The executor now values each ledger on every pass: cash plus every open trade at the price now, minus the fee for closing each of them. When that stands `take_profit_equity_pct` (1%) above the base, every open trade on that ledger is closed with reason `take_profit`.
- The base is the day's start (00:00 UTC). When the goal is reached it moves up to the banked equity (`paper_account.goal_base`), so the next 1% counts from there. The owner asked for no locks in this mode: the bot keeps trading after a banked goal instead of stopping for the day.
- A ledger with nothing open that already stands a goal above its base (a target or a single trade banked it) is rebased the same way, so the next trade is not closed the moment it opens.
- The single-trade rule stays: one trade that makes the goal alone is closed. It is now a special case of the day goal.
- Each ledger (main, max, inverse, pilot) has its own goal. Losses are not part of this rule: a ledger that is down 2% needs to come back to +1% on the day before anything is banked.
- No logic version bump, like the rest of aggressive mode: it is an exit rule behind the owner's switch.

## 2026-10-12 · Aggressive mode: a banked day goal starts a new decision cycle

Owner: when the 1% is banked and the next cycle is hours away, keep going. Banking closes every trade on the ledger, so without this the book sat in cash until the next four-hour cycle.

- When the main ledger (`primary`, or `live` once live) banks its goal, the executor leaves a request in `control_requests` (kind `cycle`). It places no orders for it and decides nothing: the request only asks the scheduler for a normal decision cycle.
- The scheduler checks every 30 seconds and starts a full cycle (all agents, three managers, risk engine), recorded with kind `goal`. That kind does not count toward the two-a-day cap on market triggers.
- No extra cycle when the regular one starts within `aggressive.goal_cycle_min_gap_minutes` (30), when a cycle is already running, or when aggressive mode has been switched off. A skipped request is closed with the reason, not carried over.
- The other ledgers (max, inverse, pilot) bank their own goal but do not start cycles: one set of decisions serves all of them, and the main ledger is the record.
- Each extra cycle costs what a regular one does in model and X usage. It needs another 1% on top of the banked level before the next one, so it cannot loop.
- `aggressive.goal_cycle = false` switches it off.

## 2026-10-12 · Aggressive mode: holding limit 48 hours instead of 24

Owner: the 24-hour limit was wishful thinking. Targets come off the 4-hour chart and stops have 1.5 times more room in this mode, so most trades would reach neither end within a day and be closed in the middle with both fees paid. The day goal (1% on the ledger) now banks profit, so the limit only has to cut trades that go nowhere. `aggressive.max_hold_hours` is 48. It applies to trades opened from now on: the limit is stored on each position at entry, and the four trades open at the change keep their 24 hours.

## 2026-10-12 · A "hold" command lengthens the limit of open trades

Owner: the four trades open when the limit went to 48 hours should get it too. The limit sits on each position and only the executor changes a running trade, so there is a new control request next to kill, pause and resume: `python -m app.control hold --hours 48`. The executor applies it on its next pass to every open position whose limit is shorter. It never shortens a limit and accepts 1 to 168 hours. Stops, targets and the day goal are untouched.

## 2026-10-12 · Logic v9: no chasing

Owner, after three days of record (main book -5.9%, the inverse book +3.2%, BTC +0.4%): "after a big pump always comes a dump". Every non-flat call extended the move that had just happened, and a quarter of them were right on the 24-hour move. Nothing in the bot could see a pump as a pump: the chart agent scores a close at the top of the range as a breakout, the indicators agent turns contrarian only above RSI 70, the X agent reads attention after a rise as bullish, and the managers were never given the day's change. One manager inferred "up 9% in 24h" from an evidence line and still went long on ENA, which then fell 7.5% to its stop.

- The risk engine blocks a call in the direction of a 24-hour move larger than `risk.chase_max_atr` (2.0) ATR, rule `chasing`, in code where the managers cannot talk around it. The opposite direction is not blocked: fading a stretched move is allowed. 0 switches the rule off; the admin's Parameters page can change it between 0 and 10.
- The evidence pack carries the 4-hour and 24-hour change in percent and the day's move in ATR for every asset, and the manager prompt (v9) says not to chase and to put the entry at a pullback when the move is already made.
- On the record, the rule would have blocked the ENA long of 11 October and the SOL long of 12 October (together -188 USDT), five of the open longs of 12 October, and the SOL short of this afternoon. It would not have blocked the shorts of 9 October, which came after moves of under 2 ATR and lost on the bounce: that was a different error, and this rule is not a cure for the hit rate.
- A threshold rather than a ban: in a trend the dump does not come, and a bot that fades every rise bleeds the other way. 2 ATR is a starting point for the owner to tune.

## 2026-10-12 · Aggressive mode: a single trade is banked at 2% on its margin

Owner: SOL and DOGE shorts were up 2.5% and 1.1% on margin and nothing would close them before their targets (12% on margin), the day goal (the book was down on the day) or the 48-hour limit. "Look at 1-3% based on a single trade and then close it." `aggressive.take_profit_trade_pct` (0.02): a trade is closed once its net profit, the closing fee taken off, is 2% of the margin put in. Checked every ten seconds, so it fills at or a little above. The day goal and the one-trade share of it stay; whichever comes first. Editable on the admin's Parameters page; 0 switches it off.

Said once: with the stops where the managers put them (SOL's is 9.5% below the entry on margin) a 2% take wins a quarter of what a stop loses, so the rule needs about four wins in five to break even. The record so far is one in four. The stops are the other half of that sum and are unchanged.

## 2026-10-12 · The site's snapshot is rebuilt the moment a trade opens or closes

Owner: the closed trades on the site lagged a close by up to ten minutes (five-minute snapshot, five-minute page poll, one-minute edge cache). The live job (every 15 seconds) now checks whether a position on the storyline track opened or closed after the last full snapshot and rebuilds and pushes it at once. The live feed carries the snapshot's time; the page compares it with the one it holds and fetches the new one with that time as the cache key, so the edge serves the fresh file. The five-minute job stays for everything else.

## 2026-10-12 · The single-trade take trails past its level

Owner, after SOL was banked on the first pass at 2.0% net: "if it's suddenly 4% it can close on 4% as well, sometimes it goes fast." Past `take_profit_trade_pct` the take is armed rather than fired: the executor records the best net return on margin (`positions.profit_peak_pct`) and closes the trade when it has given back `take_profit_giveback` (25%) of that best return, never below the level itself. A run to 4% is banked near 3%; a trade that crosses 2% and turns is banked at 2%. The exact top is not knowable, so "close at 4%" means "close just under the best it reached". Both numbers are on the admin's Parameters page.

The open-trades table on the site now shows the return on margin net of both fees, like the closed table, so a trade that is banked shows the same figure before and after.

## 2026-10-12 · Logic v10: the radical review

Owner, after a self-evaluation on three days of record (main book -5.9%, inverse +3.2%, every manager and the formula a quarter right on the 24-hour move, every call extending the move just made): "Ok go" on the list below, Grok kept as the third seat (his earlier decision; it is also the cheapest seat).

1. **Regime-aware charts.** ADX(14) on each timeframe splits trend (25 and above) from range. In a range a close at the top of the range scores against a long and at the bottom against a short, a breakout earns nothing until ADX confirms it, and a failed breakout counts double the other way. In a trend the breakout logic is unchanged. The 4h regime goes into the evidence pack and the manager prompt (v10) tells the managers to respect it.
2. **Chart vision off** (`agents.chart_vision`). Opus and Sonnet looked at the chart the code had just scored and agreed with it, for a third of the agent budget. Code-only reads now carry full weight instead of half.
3. **The managers' shadow swap off** (`llm.shadow_managers`). Each seat ran once more on the other provider for a comparison that is answered: both providers scored the same. It cost more than the three real seats together.
4. **The stop may cost at most 4% of the margin** in aggressive mode (`aggressive.stop_max_margin_pct`). The stop stays where the managers put it; the leverage and the size come down until the loss at the stop fits. A 2% take against a 9% stop needed four wins in five.
5. **Responsiveness, all in code.** Price triggers at 1.5 ATR within an hour, checked every 5 minutes on the executor's quote. The curated X accounts are read every 3 minutes and labelled by Jev for every sleeve; a credible fresh shock on a traded asset starts a cycle. A shock post against an open position, confirmed by a one-ATR move the same way since the post, closes it (reason `shock`): a label and a price fact, never one model's word. An hourly light cycle runs the agents and the formula only, for cents, and starts a full cycle when the formula flips on an asset. Up to 4 triggered cycles a day, none within 30 minutes of another cycle. All in `[triggers]`.
6. **X reads halved** to 500 a day; the poll reads only new posts, so polling often costs nothing extra.
7. **One week untouched.** `FROZEN_UNTIL` is 2026-10-19. No decision-logic change before then; bugs, UI and ops only. Ten independent bets cannot judge nine rule changes.

Not done, by the owner's decision: Grok stays. Not done, by mine: Jev as the only X labeller for bluechips (the shadow comparison has not run long enough on bluechip posts); the cycle's own labelling is unchanged.

## 2026-10-14 · The arena bot, in Python, in this repo

Owner's spec (TRADING_COMPETITION_SPEC.md) assumed a TypeScript monorepo; he chose Python inside this repo so the Bybit client, the LLM layer, the Jev client and the ledger are reused. Decisions taken while building:

- **Exchange:** bybit.com (the code never used the EU host; the EU wording in CLAUDE.md and SPEC is from the original plan). BTCUSDT linear, one-way mode, 10x cap (owner: "10 or 20?" → 10: fees scale with leverage, the edge does not).
- **Ledger:** the existing Postgres, tables `arena_*`, instead of SQLite. One database, one backup.
- **Size:** each trade puts up `margin_share` (95%) of the sub-account's available USDT as margin at the rulebook's leverage. The stop caps the loss per trade at the rulebook's stop (≤ take ≤ 10% of margin), the allocation caps the trader.
- **Net result:** Bybit's `closedPnl` from `/v5/position/closed-pnl`, which is net of both fee legs (openFee and closeFee reported beside it). To be confirmed on the first real trade; the paper twin books fees the same way.
- **Jev's conviction** is the probability-weighted level over a four-level rubric, scaled to 0..1 like the X labels' credibility.
- **Rulebook refusals** (a pair the fee rule or the stop band forbids) leave the trader flat for the round, with the refused book still published.
- **Paper first:** `arena.enabled = true`, `arena.live = false`: the three traders run on simulated fills over real prices with 1,000 USDT each; the site shows a "paper" badge. Live needs funded sub-accounts and the owner's word.
- **Not built yet:** X posts for arena trades (spec §7), the `/live` WebSocket (the site polls), round-start rulebooks from a testnet season.

## 2026-10-14 · Arena rounds also end on a time limit

A round ends when all three are benched (spec rule 8). A trader that never trades can never be benched, so one selective rulebook would hold the round open for everyone. Owner chose a maximum round length over benching for inactivity: `arena.max_round_hours` (48). When it is reached the open positions are closed at market (exit reason `bench`), the round ends with its winner, and the authors write new rulebooks. A trader that went a whole round without a trade sees that in its record.

## 2026-10-14 · Jev judges facts, not arrays; the gate is its entry probability

Owner: "Is Jev qualified enough to decide on candles?" Measured with synthetic candles against Kwakton's rulebook: on a textbook long setup Jev gave long 0.25 and said "none" at 0.73; on the mirror short, short 0.13. It leans the right way but cannot verify a multi-condition rule from arrays of numbers (the spec's first known risk). With a `facts` block computed exactly in code (per timeframe: the last candle, the close against the prior 5/10/20 candles, volume against the average, runs of closes, ranges; plus the most recent 15m breakout and what the 1m candles did since) the same probes read long 0.69, short 0.72, flat "none" 0.96. The state is the facts plus the raw candles, about 20k characters.

The separate "how clearly met" score tops out around 0.5 even on the textbook case, so it would have kept every trader flat against bars of 0.70 to 0.85. The gate is now Jev's probability for the entry it chose (about 0.7 on a textbook setup, under 0.05 flat); the score is logged beside it. The author prompt (v3) states that calibration so the next rulebooks set bars that can be met. The current round's bars stand as their authors wrote them.

## 2026-10-14 · Round 1 ended by hand; a command for it

Sixteen hours, zero trades, while BTC fell 2.2%. The facts showed a textbook breakdown at 14:00 UTC (a 15m close below the prior 20 lows on 2.15× volume); Jev's short probability reached 0.58 for Kwakton against its bar of 0.70, 0.50 against Kwekton's 0.74, 0.38 against Kwikton's 0.85. The bars were written before anyone knew the scale, and the bounce-since-breakout fact was measured over a window that included the breakout candle's own minutes (fixed: only 1m candles after the 15m candle closed count). Rather than wait out a round that could not fire, the owner's round is ended by hand and the authors rewrite under the v3 instructions. `python -m app.control arena-round` (`make arena-round`) leaves a control request the arena applies on its next minute: open positions closed, the round ended with its winner, new rulebooks. The executor ignores that kind.

## 2026-10-15 · Arena: the rules trade in code; Jev is out of the entry decision

The spec's first risk came true and was measured: Kwakton's round-2 entry rule, checked in code against the real candles, was fully met five times on 2026-10-14 (16:30, 16:35, 20:40, 21:20, 21:25); at those minutes Jev answered "none" at 92–97% with 1% on long, facts block and all. Across 464 looks per trader its best entry probability was 0.39. The owner chose to take Jev out of the entry decision.

- Each rulebook now carries its rules in a small checkable form (`app/arena/conditions.py`): a timeframe, a candle field, a comparison and a reference that is a number, another candle's field or a max/min/avg over a lookback, with an optional percentage form and scale. The author writes both the conditions and the words; the words are for people, the conditions trade.
- Every minute code evaluates them exactly: all long conditions met and no short → long; any no-trade condition met → nothing; any exit condition met, or the hold limit, → close. No model is consulted. A rulebook without conditions falls back to the old Jev path, so the current round keeps running until it is ended.
- The site shows the conditions under each rulebook and "long rules 75% met · short rules 25% met" on the cards; the decision rows keep the same shape (`p_long`/`p_short` are the share of conditions met, `conviction` 1 on an entry).
- The Jev decisions of rounds 1 and 2 stay in the ledger as the public record of what was tried.

## 2026-10-15 · A plan approved while in the trade is not a re-entry

ETH short took profit at 2,321 and four seconds later the executor opened a new ETH short at 2,321 on the plan the 02:02 cycle had approved while the first trade was open. Owner: too fast. A plan approved while a position in that asset was open on that book was approved as "nothing to add"; once the position closes it is skipped (note "approved while in a trade; not re-entered") and the next cycle judges the market anew, chase rule included.

## 2026-10-19 · The DEX mirror, paper mode, labelled

Owner: build and deploy dorkbot on a DEX now, testnet first, with a clear label; assets, account and the legal check follow. Built (docs/DEX_PLAN.md): `app/dex/` with the Hyperliquid adapter behind an interface, a paper twin, the mirror loop (follows the main book's open and closed positions, sizes by the same margin share of its own equity at the plan's leverage, the stop and take at the main book's distances from its own fill, the venue's trigger orders as the safety net, reconciliation every pass, a mismatch blocks entries), tables `dex_*`, a compose service `dex`, `dex.json` every 15 seconds to R2, and dex.dorkbot.dev with the mode as a badge: PAPER now, TESTNET once a key is in `.env`, LIVE later. Hyperliquid lists all ten assets on the mainnet (PEPE as kPEPE, in thousands); the testnet lacks XRP and ENA, which are skipped there. No key, no address and no funds exist yet: the mirror runs on paper over the testnet's prices.

## 2026-10-19 · Logic v11: the week's review, and the first step toward one mode

The v10 week: 34 trades, 71% winners, the main book +4.4% (about 0.6% a day), shorts 32 for +292, the two longs -150, 32 of 34 trades at 1x because the stop cap met stops 6-9% from the entry. Owner: one bot, one config that mostly stays; aggressive mode was a test. v11 changes decisions in two places and removes dead weight:

- `aggressive.stop_room` 1.5 → 1.0 and `risk.hard_stop_atr` 1.0 → 0.5: the same plans run at about 2x inside the 4% cap, so a 2% take needs a 1% move and half the time. The loss at the stop stays capped.
- No Polymarket trigger: the daily markets fired most of the week's 32 triggered cycles ($26) for a reading that weighs almost nothing.
- One paper book: the max and inverse tracks open nothing new; their open positions run out under their stops. The shadow comparisons from v6-v8 are no longer computed.

Deferred to v12 after a week: fold aggressive mode into the only mode (drop the locks except the emergency brake, drop risk-per-trade as a parameter, decide the day goal on a count of what its sweeps closed), remove the Polymarket agent, collapse the config to one trading section.

## 2026-10-20 · Logic v12: the stop placement that forced 1x

Every plan since v11 still came out at 1x. The managers set stops at 1.4 to 1.8 ATR (2 to 2.8%); the stop-hunt placement then moved the soft stop past up to three levels with half an ATR beyond each, to 4.4 to 5.1%, and the hard stop sat half an ATR further; the cap divided 4% by 5.5% and landed on 1x. The wick-out record meant to judge that placement holds seven stopped trades and no verdict. Owner: ok. The placement now moves at most once and never further than half an ATR from the managers' stop, and the size follows the soft stop, the one that fires on a close; the hard stop stays the touch backup half an ATR further, so a touch-stop loss can exceed the cap by that half ATR. The cap still floors at 1x: an alt whose stop is wider than 4% at 1x still trades and still loses more than 4% (PUMP today, -12.4%); blocking those is a separate decision. The untouched week restarts to 2026-10-27.

## 2026-10-20 · Logic v13: the managers see the book

Since M6 the pack's `open_position` was always null: the three managers judged every asset as if the book were empty, which is how the bot came to be long BTC and short every alt in the same hour, and how it re-called assets it already held. Owner: obvious that the managers should see the book. Each asset now carries its open position on this book (side, leverage, entry, stop, target, hours open, result so far on margin, net of fees and interest at spot, the same figure the site's open table shows), and the pack carries `book`: the assets held long and short, the count and the open result on the margin in use. The prompt (pm.md v11) tells them a held asset is not re-entered, a call against a position asks for the reverse and must name what turned, and a book long one side of the market and short the rest needs a reason per alt. Nothing changes in the risk engine or the executor; the managers only know more. The untouched week restarts to 2026-10-28.

## 2026-10-26 · The brief of 2026-10-26: what was applied

Owner ticked 1, 4, 5 and O4 of the weekly brief; 2 and O5 go to the 2026-11-07 review with a backtest; 3, 6, O1, O2 and O3 stay unticked.

- **Pilot fee accounting (1, O4).** Bybit charges a spot buy's fee in the coin bought. The gateway booked `cumExecFee` as quote for both sides, so a long's entry fee and a short's exit fee were in base units: the PEPE pilot long of 2026-10-23 carried a fee of 2,373.83 on a notional of 11.10 (2,373,823 PEPE × 0.1%, worth 0.011 USDT), DOGE shorts carried 0.33 instead of 0.03. `_fill_of` now converts a buy's fee at the fill price. `scripts/restate_pilot_fees.py` restates the affected pilot rows (fee, net result, margin result) and moves the difference through the pilot ledger; the memo's pilot figures before this date are void. The paper books were never affected (the simulator charges quote).
- **Feeds (4).** FRED: three attempts per series with a growing pause, one failing series no longer loses the others, the run fails only when nothing came back; the last observations stay in the table as the fallback and the macro agent already reports their age. Margin terms: three attempts per coin, partial runs allowed. Every full cycle logs the sources older than their limit (`STALE_AFTER`), and the memo counts the week's cycles that ran on stale input. Evidence: macro.fred failed 29 times and bybit.margin_terms 43 times in the week to 2026-10-26.
- **Exit evidence (5).** Positions carry `mfe_pct` and `mae_pct`, the best and worst price excursion while open, updated every executor pass; a time exit logs how far the trade got toward its target. The memo reports the week's time exits. No exit parameter changes until thirty time exits exist (the dead-trade rule on the v14 list waits for this).
- **The memo and Optima no longer describe a bot that is gone.** The brief of 2026-10-26 defended a two-of-two veto (two of three since v6), judged the max and inverse books (closed since v11), counted template posts (gone since the 24th) and proposed cutting a chart-patterns model that makes no calls. The facts now carry `logic` (version, the consensus rule, active and closed books from the last 14 days of opens, the last six logic versions as `already_decided`), `stale_input_cycles`, `time_exits` and, for Optima, `tasks_called_last_7_days`; the charts-first, solo-call and three-seat comparisons are gone from both; memo.md v8 and optima.md v2 tell the models to hold to `logic`. The brief states the logic in force and lists what is already decided.
- **Found on the way, not applied:** `catalysts.shadow_model = "claude-sonnet-5-5"` still labels every X post and catalyst beside Jev (559 calls, $3.72 this week) although the comparison was closed at v11. That is Optima's O1 and it was right; the line is the owner's to set.

## 2026-10-26 · The ledgers tied back to their rows

Found while restating the pilot: every paper ledger lost each trade's entry fee twice, once from cash at the open and again inside the net result at the close. The max and inverse books, with nothing open, sat exactly their summed entry fees below what their rows imply (76.22 and 51.72). The primary book also carries a credit of about 290 from the pass of 2026-10-15 02:36 UTC that no row explains; position id 101, opened in that pass, is gone from the table, and the equity jumped 277.56 at that second while the four closes of that pass netted -45.9. Fixed: the open deducts the margin only. `scripts/restate_ledgers.py` sets every ledger's cash to starting capital plus the net of its closed trades minus the margin of its open ones, and its realized result to the sum of its rows; the executor recomputes equity on the next pass. The public record's equity curve before this date stays as it was logged; from here the primary book's figures are lower by the drift and the unexplained credit. Before/after values are in the memo of 2026-10-26.

## 2026-10-26 · Logic v14: one mode, one book

Owner: "the goal is to have one bot that does everything with a config that stays most of the time the same"; the structural half of the v14 list shipped today, the evidence half (pullback resting, dead-trade rule, chase window, ADX band, weights) waits for the 7 November review.

- **One mode.** The aggressive profile is the bot; the admin switch and `[aggressive]` are gone, its values live in `[trading]`. No day-loss stop, no drawdown pause, no direction locks, no daily trade limit. The emergency brake stays, at -25% against starting capital, next to each trade's own stop, the liquidation guard, the kill switch and a brake set by hand or by a reconcile mismatch.
- **No risk-per-trade parameter.** The risk per trade follows the stop cap: capital share (20%) × stop cap (4%) = 0.8% of equity at the cap; the leverage lands where the cap puts it, at most 3x (owner 2026-10-21: "up until 3x is a safe leverage").
- **One book of six.** BTC, ETH, SOL, XRP, DOGE, ENA in one pool; PEPE, HBAR, PUMP and SPX6900 out. Evidence (week to 24 Oct): the four produced five of 130 calls and two of the three worst stops; 72 cycles found nothing in PEPE. The sleeves and their budgets, caps and locks are gone; ENA keeps the catalyst reading in place of Polymarket through `catalysts.assets` and `agents.weights_by_asset`, and Jev labels its posts (`x.models_by_asset`).
- **A stop that does not fit the cap at 1x blocks the trade** (`stop_exceeds_cap`). The three stops of the v10-v13 weeks averaged -8.4% against a 4% cap.
- **The take floor rides gains beyond 2%:** floor = 2% + half of (peak - 2%). On the 33 winners since v10 it would have changed nothing (no peak above 2.28%); it costs nothing until the market gives more.
- **One triggered cycle per news story** (`triggers.same_story_hours` 6): the same ETH story fired three cycles on 24 Oct.
- pm.md v12 (six assets, 48h, no sleeve paragraph), post_writer.md v11, the site says "six assets in one book". `FROZEN_UNTIL` 2026-11-07. The max and inverse ledgers stay as records.

## 2026-10-27 · The primary equity history rewritten to where the book was

Owner: the ledger correction of 2026-10-26 16:29 UTC showed on the site as a 2% cliff on the 26th, although the credit it removed had been in the book since 2026-10-15 02:36 UTC. `scripts/restate_snapshots.py` took 277.56 (the jump that pass recorded beyond its closes' net result) out of every primary equity snapshot from that pass until the correction. The 15 Oct jump is gone from the curve; the 26 Oct step shrinks to about +0.8%, the refunded double fees. Drawdown on the record reads -2.9% instead of -4.6%.

## 2026-11-04 · Logic v15: the chase limit at 1 ATR, a control book, the DEX paused

Owner, after the v14 review: "no way to act faster?" The answer was a replay (`app/backtest_geometry.py`): every primary trade since the record line walked over its own 15-minute candles under the rules on the table. The results, same entries and same market:

| variant | trades | result | profit factor |
|---|---|---|---|
| v14 as it runs | 58 | -429 | 0.59 |
| v10 stops at 1x | 58 | -426 | 0.56 |
| v10 stops + dead trade at 24h | 58 | -318 | 0.56 |
| skip entries following a 24h move beyond 1 ATR | 30 | -87 | 0.80 |
| the same + dead trade at 24h | 30 | -14 | 0.95 |

So the exits are not the lever (v10's week was the market), the dead-trade rule does not pay, and the only thing that moves the result is not taking entries that follow a move: on the logged calls, following a move beyond 1 ATR was right 26% of the time the next day, fading one 79%. No variant is profitable; the entries carry no edge in this market.

Applied: `risk.chase_max_atr` 2 → 1. A control book on paper (`track = "control"`, ledger 6, the old max track's slot in the risk engine and the executor) takes the same decisions at `risk.control_chase_max_atr` = 2, so the two limits are judged on the same days; it is not posted and not on the site. `dex.enabled = false` until the primary shows a profit factor above 1 on thirty trades. Not applied: the v10 stop geometry, the dead-trade rule, the trend gate (the regime label read "trend" on 233 of 236 calls, so it would have filtered nothing), the agent weights. Review 2026-11-18. The replay runs in a minute against the live record and every proposal gets its table before it ships.

## 2026-11-04 · Arena season two

Owner: "nobody is winning, can we at least get one winner?" then "season two". Season one, fourteen 48-hour rounds on minute-to-hour candles at up to 10x: 12 of 39 trades won, the average trade moved 0.44 to 0.80% in two hours, fees of 0.11% × leverage took the rest; re-costed at 1x with maker entries all three traders stay under water (-6, -18, -40), so the rules had no edge at that horizon and the structure (two losses bench, a new book every two days) never let one be judged. Season two is built for the opposite: 4-hour and daily candles only (`arena.allowed_timeframes`), leverage 1x or 2x, entries as limit orders at the signal close at the maker fee (`maker_entries`), one entry a day and four hours after a close, week-long rounds with the book fixed, three losses to bench, and every author sees the other two traders' last books and results. `arena.season = 2` ends the running round on start, restarts every index at 100 on the same allocation, and the views count this season only; `/arena/v1/seasons` keeps season one's scoreboard, shown on the site. arena_author.md v6. No promise of a winner in a market that keeps chopping; the rules allow sitting out.

## 2026-11-12 · Logic v16: the slow books

The owner asked for a ground-up review and rethink (docs/RETHINK_2026-11.md) and approved all four recommendations: the slow trend book becomes the main book; long or cash as the champion with the short leg as a second paper book; the goal restated; the managers kept as the daily challenger.

**The evidence, in one paragraph.** Since the record line 92% of the trades were shorts while the six assets fell 19%, and the book lost 1.9%; before fees it made +22, against 216 in exchange fees and 211 in model spend. Every manager seat was worse than a short opened at an average moment at every horizon from four hours to seven days. The indicators score is noise on eleven months of 4-hour history. One-day rules lose after fees in every era since 2018; a multi-week trend rule earns in every era, including six years nobody had looked at before the rule was fixed. A 2.2% take with a 4% stop turns that trend signal from +68% a year into -83%.

**What is built** (SPEC §16). `app/strategy/trend.py` (the signal), `app/strategy/books.py` (books and ledgers), `app/risk/rulebook.py` (the daily rule cycle and the sizing; rows in `rule_plans`), the executor's slow path (a position carries `book` and `plan_id`; it opens on its book's fresh row, is exempt from the trailing stop, the per-trade take, the day goal and the time stop, keeps the disaster stop, the news-shock exit, the kill switch and the brake, and closes with reason `signal` when the latest row no longer wants its side), the scheduler's rule job at 00:16, 00:46, 01:16 and 01:46 UTC (idempotent: one row per book, asset and day), `app/decision/skill.py` (skill against drift; it reproduces the review's table on the live decisions), the memo's books table, skill table and cost share, and memo.md v9 with the restated goal.

**The variant built is the variant tested.** `whole_book()` in `scripts/review_history.py`: one whole position per asset on two of three votes, sized at the entry at a 25% volatility target, a 15% disaster stop with the sit-out rule. Trend book, 2018 to November 2026 after 0.1% a side: Sharpe 1.24 (1.13 since 2022), growth 41% a year (23% since 2022), deepest drawdown 22%, worst year -9%, about 146 orders a year; by year -9, +15, +89, +293, -3, +76, +55, -1, +6. The continuous version in the review document (rebalanced daily to the vote count and the volatility) has the same Sharpe since 2022 and needs position resizing the executor does not have; 25% instead of 40% brings the whole-position variant to the same drawdown. The short book alone: Sharpe 0.19, growth 2% a year, deepest drawdown 37%, +8% in the last month. Honest limits: a backtest on today's coin list (it holds on BTC and ETH alone); three small down years in nine; the edge has been shrinking since 2021.

**The takeover is staged.** `strategy.main_book = "managers"` now: the managers' fast book (v15) runs unchanged on the public record and the three slow books trade on paper ledgers 7 (`trend`), 8 (`short`) and 9 (`seats`) beside it, to prove the plumbing; the edge is the nine years, not these two weeks. Planned for 2026-11-26, on the owner's word: `main_book = "trend"`. That one line moves the trend book to the primary ledger, closes the fast book to new trades on every ledger (primary, control and the real-money pilot), cuts the managers to one full cycle a day and drops the trigger, light and goal jobs. The switch day also needs, and does not yet have: the managers' prompt reworded for one call a day (pm.md), the public site's wording and target column for rule trades and a new record line, the X post record for a rule trade (no target, the reason is the signal), a decision on whether the pilot follows the champion with real money, and the DEX mirror back on only at the owner's word.

**The promotion rule for the managers**, fixed in advance: positive skill against drift at three and seven days over at least a hundred calls on sixty days, and a challenger book that beats the champion after costs over three months. Until then they get no capital. The role designed for them after that is veto, not vote: cut the champion's position in an asset for a few days with a stated reason, never add to it.

**The goal.** Beat cash and beat holding BTC over any twelve months with a drawdown under a quarter. The 1%-a-day goal is retired: the best-evidenced book earns 0.05 to 0.085% a day, and no leverage reaches 1% without a month like its worst wiping the account out.

**How we work from here.** A change to a slow book's rule ships only with its long-history table; the managers are judged on skill against drift and on the challenger against the champion on the same days; the memo reports cost as a share of equity. Fifteen logic versions in thirty days tuned on weeks of trades is the thing not to repeat.

**A note on how this was built.** A nine-reader workflow meant to map the blast radius before the implementation hit the account's usage limit and returned nothing; the sweep was done by targeted search instead (every query over positions, every list of ledgers), and the change was reviewed after the fact.

**The review before the deploy** (three independent readers: the executor's slow path, the rule cycle against the tested rule, the scoreboard). The rule as built equals `whole_book()` to rounding. Twelve findings, all fixed before anything reached the server:

1. *The fast book's leverage cap read the slow books.* `losing_days_in_row` summed every closed position, so a trend position ending on its signal after a month could halve the managers' leverage. It reads the fast book only now.
2. *Paper borrow interest was never charged, on any book, since M4.* The interest clock was the row's `updated_at`, which every pass resets, so no whole hour ever passed. A position has its own clock now (`positions.interest_at`, a new migration). This matters from today because a slow short is held for weeks. From this deploy every book, the public one included, pays its borrow by the hour; positions open at the deploy are charged from their opening. History is not restated: the amounts were a few cents per trade. (Corrected 2026-11-14: the nine-year table already charges a short 4% a year for its borrow, `BORROW_DAY` in `scripts/review_history.py`, so the short book's 2% a year is after borrow costs.)
3. *The day goal valued slow positions* and would have logged goals and moved `goal_base` on slow ledgers, and after the takeover swept leftover fast positions on the primary on the trend book's gains. A slow book and its ledger have no day goal.
4. *A slow book could be pointed at a real or a fast ledger by a track name.* Config and executor both refuse `pilot`, `live`, `control`, `max`, `inverse`, a shared ledger, and `primary` other than through the switch; a rule ledger is stored as paper whatever the process mode.
5. *A ledger a book has left kept its last running mark.* Its equity is settled after each close and written once more.
6. *A config reload could leave the executor half switched* (fast book shut, trend book still on its old ledger). The layout is read once at start; a changed `[strategy]` is logged and waits for the restart.
7. *The shock exit used the ATR of the entry day* on positions held for weeks. It reads the day's four-hour ATR for a slow position.
8. *The 1% entry clamp shifted a slow short's far target below zero* and moved its disaster stop off 15%. A rule plan's levels scale with the entry.
9. *The skill table measured from the decision's spot*, the last closed four-hour candle, so a triggered cycle was credited with the move that triggered it. The base is the 15-minute close at the decision.
10. *The memo's thirty-day table cannot hold the sixty days the promotion rule asks for.* A ninety-day check of the rule's first half is added (`promotion`, memo.md v10).
11. *The memo printed "None"* for a book without a ledger or a first trade.
12. *The model lacked the index the migration creates* on `rule_plans`.

One old test (the fast book's shock exit) was made independent of how long the suite takes: it built a post ten minutes before the module was imported and failed whenever the run stalled for more than five.

**Deployed 2026-11-13, 14:45 UTC** (code first, then the `[strategy]` section, the only difference with the server's config). The first rule cycle was run by hand at 14:46 UTC: the trend book is in cash on all six assets, the short book opened six shorts and the challenger two (ETH and SOL, the managers' first call of the day), all on paper; nothing opened on the primary or the pilot. Those first entries are fifteen hours after the daily close they rest on (BTC and ETH were 3% lower by then; the levels scaled with the entry). From 14 November the job decides at 00:16 UTC. The skill table measured from the 15-minute close on the same 386 consensus calls since 12 October: one day -0.26 (was -0.19 from the stale spot), three days -0.81 (-0.75), seven days -2.17 (-2.14); every seat is still negative at every horizon, the third seat at one day most changed (-0.04 to -0.20). Bybit's borrow rates for the six coins run from 0.5% a year (BTC) to 5.2% (DOGE), in line with the 4% a year the nine-year table already charges a short (corrected 2026-11-14: an earlier version of this entry said the table was before borrow costs).

## 2026-11-13 · The X poster stops hammering a closed door

Found while verifying the v16 deploy: no post had gone out since 4 November, and since 8 November thirteen close posts were refused by X with HTTP 429 and each was retried on every executor pass, every ten seconds. That is about a hundred thousand rejected requests a day, for five days, from an account X had already flagged once. The flush had no wait and no end.

Now (`app/social/poster.py`): a failed send waits before its next try, half the post's age with a floor of five minutes and a ceiling of six hours; a 429 stops the whole queue until X's window reopens (fifteen minutes, or the reset time X gives, at most six hours); a post that could not go out within a day is closed unsent, because a week-old trade is not news and a burst of old posts when a limit lifts is what gets an account flagged. Eleven of the thirteen stuck posts expire on the first pass; the two from 13 November are tried a few more times. The counts of posts (daily cap, costs, report, admin) count posts that went out, not rows that were closed.

Why X refuses: the reads say it. Since 2026-11-06 04:02 UTC every search answers "402 Payment Required" (3,632 times in a row per query by the 13th), so the X API account is out of credit; the posts get 429 on top. Only the owner can top it up. Until then the X agent, the news trigger and the shock exit have no new posts to work with, and nothing is posted.

**An outage like this is reported from now on.** It sat for a week because the X reads are not fetch jobs, so the memo's "failed fetches" never listed them. `ops.failing_sources` reads `data_sources`: no success for six hours, errors in a row and an error in the last day. The scheduler mails the owner once a day while any input is in that state (job `sources`, 07:05 UTC), and the weekly memo lists it first (`failing_sources`, memo.md v11).

## 2026-11-13 · The scheduler froze on its own two X fetches

16:32 UTC, minutes after the X API credit came back: the three-minute X poll and a triggered cycle's X agent started in the same second. Both write the `x.curated.q*` markers, each in its own session, and wait for X between writes. The second one's UPDATE waited on the first one's open transaction; the database calls are synchronous on the scheduler's one event loop, so the first could never run again to commit. No heartbeat, no cycle, no job for eight minutes, until the scheduler was restarted by hand. An old race, unrelated to v16; it needed the poll's three-minute grid to land on a cycle's first second.

Two changes. The curated fetch takes a lock per event loop, held until its markers are committed, so the poll and a cycle take turns (`app/agents/x_sentiment.py`). And every app database connection carries `lock_timeout = 20s` (`app/db/session.py`): a statement that waits that long on a row lock raises, is logged and is retried on the next pass or job, instead of holding a whole process still. For the executor that is also the safer side: a tick that fails is retried ten seconds later, a tick that waits evaluates no stop at all.

## 2026-11-14 · How long a trend-book trade lasts (measured, not assumed)

Asked by the owner; the answer corrects what he was told ("weeks, sometimes months"). On the book as built, 2018 to November 2026, 643 trades, 73 a year: the median trade lasts 3 days and the mean 11. 55% close within three days and lose 2.7% on price on average: the majority of votes flips back. 12% last longer than a month and carry the whole result (mean +43% for 31 to 60 days, +253% beyond). A third of the trades win; the mean win is +35% and the mean loss -4.6%. An asset is in a position 48% of the days. Thirty of the 643 ended on the disaster stop. The short whipsaw trades are the price of the rule, not a defect found; a filter against them is a rule change and needs its own nine-year table.

## 2026-11-24 · The takeover waits for the market to turn

Owner, two days before the planned switch: the fast book looks green, he is not ready for real money, and he wants a stable version. The numbers since the deploy: public book +2.2%, control +3.6%, challenger +3.4%, short book +7.3%, trend book in cash, while the six coins fell 7 to 25%. The last thirty trades of the public book: 28 shorts, 24 won, +361 while BTC fell 19%; the thirty before, same behaviour in a flat market, 14 won, -320.

The claim that the green is the market and not the bot has not been tested the other way, so it will be: `strategy.main_book` stays "managers", the fast book stays frozen as it is (v15 logic), the slow books keep running on paper beside it, and the takeover is reviewed two weeks after the trend book's first buy, which is how a turn shows up. The executor mails the owner when the trend book buys or sells. The manager seats stay on their current models (Fable 5.1, gpt-6-astra, grok-4.7; Fable 5.2 and gpt-6.2-astra were tested as drop-ins on 24 November and are 20% cheaper) so the test is of one line-up. The switch-day work (the managers' prompt for one call a day, the site wording and record line, the post format for rule trades, the model swaps) waits with it. Cost of waiting: about 6 dollars a day in model spend.

## 2026-12-08 · A provider out of credit is reported within the hour

The OpenAI credit ran out at 08:32 UTC. Until the owner topped it up around 18:00 the second manager seat and the macro agent were missing from every cycle (21 failed calls), and nothing told him; he noticed because the bot "seemed down". It was not down, and no trade was affected, since nothing opened that day. The failure mail of 13 November only watched data sources. `ops.failing_providers` now reports a model provider with three failed calls in a row since its last answer, at once when the answer is about the account (credit, quota, key) and after six hours otherwise. The check runs every hour instead of once a day and mails when something new starts failing, then once a day while it lasts.


## 2026-12-08 · The public record starts at version 15, and the front chart keeps its dots

Owner: the site still counted from version 10, which is no longer the book that trades. `site.record_since` moves from 2026-10-12T19:33Z to 2026-11-04T23:32Z, the first v15 cycle, and the heading reads "since 4 Nov 2026 (version 15)". Nothing is restated: the public numbers (return, drawdown, benchmarks, trade list) are computed from the line, and the earlier trades stay in the ledger and the admin. This is a display line only; the logic stays frozen and the takeover still needs its own record line when it comes.

The dots: since October the front chart dropped every trade dot once more than 40 groups were in view (`site/app/charts.tsx`), which was meant for clutter and silently became "no dots on all" when the record reached 50 groups. Now the bucket widens until at most 40 dots are left, so a long record merges its dots and keeps the green and red. The overlay still shows every group.

## 2026-12-12 · The manager line-up for the next version

Owner: the next version runs the three seats on `claude-fable-5-2` (pm_1), `gpt-6.3-astra` (pm_2, in place of the 6.2 tested on 24 November) and Grok 4.8 (pm_3) once xAI releases it. Checked today from the server: OpenAI lists `gpt-6.3-astra`; xAI's newest is still `grok-4.7`, so the third seat stays on 4.7 if 4.8 is not out by the switch. Nothing changes now: the seats stay on Fable 5.1, gpt-6-astra and grok-4.7 until the takeover review, so the challenger test is of one line-up. Before the swap each new model needs what 5.2 and 6.2 got: the same calls on one evidence pack against the schema, and a price row in `config.toml` (6.3 and 4.8 are not priced or tested yet).

## 2026-12-12 · Why the X account went quiet, and the close date on the site

Owner: "it's not posting on X anymore." Two causes. No trade closed between 30 November and today, and the account posts closes only. And before that the auditor had been throwing good posts away: since the 24 October rule that a failed draft is skipped, never templated, 20 of 55 close posts were skipped, the last two closes among them. The skip notes say why. The auditor's prompt (v2) still called the exit, the move on price and the holding time "required" in a close, while the writer (v11) is told they are optional, so most skips read "close post omits the required % on price"; it was not told whether a post opens or closes, so it also failed closes for an opening's missing stop and target; and it failed rounding ("thirty" for 30 hours, "two days" for 42, +1.7% for 1.71). On top, the paper marker the code appends, "still dorking around", is exactly twenty characters, the repeat check's threshold for a sentence, so every draft that got that marker failed as "a sentence already used".

Changed: the auditor prompt (v3) judges what a post says and never what it leaves out, accepts rounding and what follows from the record, and stays strict on wrong numbers, invented facts and advice; `audit_draft` passes the kind; `repeats_archive` no longer counts the code's own markers. Skipped posts are still skipped, never templated. Not trading logic, so the freeze is untouched.

The site's closed-trades table gets a "closed" column (Brussels time, UTC in the tooltip) and the trade bars in the detail view carry the close day.
