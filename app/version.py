"""Logic version: bumped when the decision logic changes in a way that makes earlier
decisions not comparable. Stored on every cycle row.

16 2026-11-12  the slow books (owner, after the review in docs/RETHINK_2026-11.md): a trend
              rule (three votes on 14, 28 and 56 days, one whole position per asset sized by
              volatility, long or cash, no take-profit, no leverage, a 15% disaster stop)
              runs as the champion on its own paper ledger, its short leg and the managers'
              daily call (the challenger) on two more. The managers' fast book is unchanged
              until the takeover switch (strategy.main_book = "trend", planned 2026-11-26).
              The 1%-a-day goal is retired.
15 2026-11-04  the chase limit at 1 ATR (owner): a replay of the 58 trades since the record
              line over their candles put entries that followed a move beyond 1 ATR at a
              profit factor of 0.56 against 0.80 without them, while no stop geometry and
              no dead-trade rule moved the result. A control book on paper takes the same
              decisions at the old 2 ATR limit. The DEX mirror is paused. Review 2026-11-18.
14 2026-10-26  one mode, one book (owner): the aggressive profile is the bot and the
              switch is gone; no locks but the emergency brake; the risk per trade follows
              the stop cap (capital share × 4%) and leverage caps at 3x; six assets in one
              pool (PEPE, HBAR, PUMP, SPX6900 out); a stop that does not fit the cap at 1x
              blocks the trade; the take floor rides half of any gain beyond 2%; one
              triggered cycle per news story. pm.md v12. Review 2026-11-07.
13 2026-10-20  the managers see the book (owner): each asset carries its open position
              (side, leverage, entry, stop, target, hours open, net result on margin) and
              the pack carries the book's longs, shorts and open result, with a rule in
              pm.md v11 not to re-enter a held asset and to justify a book that is long
              one side of the market and short the rest. The week restarts (2026-10-28).
12 2026-10-20  v11 did not reach 2x: the stop-hunt placement chained past up to three
              levels and put the soft stop at twice the managers' distance, and the size
              followed the hard stop half an ATR further still. Now the placement moves at
              most once and at most half an ATR from the managers' stop, and the size
              follows the soft stop. Owner's decision; the week restarts (2026-10-27).
11 2026-10-19  the week's review (owner): stops where the managers put them (stop_room 1.0)
              and the hard stop half an ATR beyond the soft one, so the 4% stop cap allows
              about 2x instead of forcing 1x (107 of the v10 week's plans); no Polymarket
              trigger; one paper book (max and inverse stop opening); the v6-v8 logged
              comparisons no longer computed. One week untouched (FROZEN_UNTIL 2026-10-26).
10 2026-10-12  the radical review (owner): (1) regime-aware charts: ADX(14) on the 4h splits
              trend from range; in a range the edges score against the move, a breakout
              earns nothing until ADX confirms, and the managers see the regime in the
              pack; (2) chart vision off (it confirmed the code at a third of the agent
              budget) and the managers' shadow swap off (it cost more than the three
              seats); (3) the stop may cost at most 4% of the margin in aggressive mode:
              the leverage comes down until it fits; (4) responsiveness in code: price
              triggers at 1.5 ATR per hour checked every 5 minutes on the live quote,
              a 3-minute X poll of the curated accounts labelled by Jev that starts a
              cycle on a credible fresh shock, a shock exit when such a post is confirmed
              by a one-ATR move against an open position, and an hourly code-only light
              cycle that starts a full cycle when the formula flips on an asset; up to
              4 triggered cycles a day; (5) X reads halved to 500 a day. Then one week
              untouched (FROZEN_UNTIL 2026-10-19).
9  2026-10-12  no chasing: the risk engine blocks a call in the direction of a 24-hour move
              larger than `risk.chase_max_atr` (2) ATR, and the managers see the 4h and
              24h change and the day's move in ATR in the pack with an instruction not to
              chase (pm prompt v9). Three days of record: 42 non-flat calls, a quarter
              right on the 24h move, every one extending the move that had just happened.
              Owner's decision.
8  2026-10-11  a sleeve's day-loss stop still closes every position in the sleeve, but
              locks new trades until 00:00 UTC only in the direction that lost; a further
              loss of the same size locks the whole sleeve. Owner's decision.
7  2026-10-11  the conviction bar for borrowing (and so for every short) goes from 0.5
              to 0.4: with the lowest conviction of the agreeing managers counting, 0.5
              blocked nearly every short. Owner's decision.
6  2026-10-11  three managers, two of three decide: Daerm (Grok 4.7) takes a third seat.
              A trade needs at least two managers calling the same direction and nobody
              the opposite one; all agreeing = full size, two with the third flat = half
              size. A manager without an answer (or the third past its deadline) is left
              out and the other two must agree. Owner's decision during the freeze; the
              old two-of-two rule is logged beside it for the review.
5  2026-10-10  alt sleeve only: the Polymarket agent is replaced by the catalyst agent
              (Djaf, TypeSafe Jev): project and alt-news X accounts, Bybit announcements
              and the unlock calendar, classified by Jev, scored with time decay in code;
              Jev also labels the alt sleeve's X posts. Sonnet runs beside it in shadow.
              Bluechips unchanged. The 2026-11-07 review date stands.
4  2026-10-10  two sleeves: bluechips (BTC, ETH, SOL, XRP, DOGE; 70% of capital, 1% risk,
              leverage to 10x) and alts (PEPE, HBAR, PUMP, SPX6900, ENA; 30%, 0.5% risk,
              3x, depth caps, Polymarket weight ~0, X and charts up, Sonnet vision). Each
              sleeve has its own day-loss stop, exposure cap and go-live evaluation; the
              beta cap also applies across both. FROZEN until the 4-week review
              (2026-11-07): no decision-logic change before then.
3  2026-10-10  Orak v3: range buckets as a full distribution, volume floor $200 with
              volume weighting, horizons weighted 0.3/0.4/0.3, a 4h shift beside the 24h
              one, year-end markets as evidence for the PMs.
2  2026-10-10  universe BTC, ETH, SOL, XRP, DOGE (BNB and SPX6900 dropped); depth-based
              leverage cap per asset replaces the SPX6900 cap; correlation-aware exposure
              cap (beta-weighted, 1.5× equity); soft/hard stops with the level buffer.
1  2026-10-08  initial logic (SPEC §6-§9).
"""

LOGIC_VERSION = 16
# v10 (owner 2026-10-12): one week untouched, then judge; the 4-week review stays 2026-11-07
# Owner 2026-11-24: the takeover planned for 26 November waits. The fast book made 2.2% in
# the eleven days since the deploy, short 28 times in 30 while the market fell a fifth; he
# wants to see the same logic through a market that turns before deciding. Nothing in the
# logic changes until then; the trend book mails him when it buys, which is the sign.
FROZEN_UNTIL = "the takeover review, two weeks after the trend book's first buy"
