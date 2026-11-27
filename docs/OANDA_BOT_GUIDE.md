# OANDA Bot Guide

The 12 bots on the OANDA Bot Performance Dashboard. All are OANDA **practice** accounts, one account per bot, all running as of 2026-11-17.
Read from each bot's `.cfg` and launch flags in `C:\Projects\AI-Trading\WTA-Oanda`. Times are New York (ET).

**Shared basics.** Every bot is built on WTA-Bot-OANDA (v1) and changes only what's listed under it. So it uses v1's order handling, logging and gates unless that's switched off.

- **"Any time" mode** (`--anytime`, or session hours off in the cfg): the bot enters whenever OANDA reports the market open and never force-flattens. Open trades keep their OANDA stop, take profit and trail overnight and over weekends.
- **R** is the distance from entry to the initial stop.
- **"+0.25R / 0.5R trail"** means the trail turns on once the trade is 0.25R in profit, then follows 0.5R behind the best price.

---

## WTA signal-engine bots

**WTA-Bot-OANDA (v1)**
- **Logic:** Runs the WTA Signal Engine, a Python port of the WTA SuperTrend indicator, with Claude's WTA rules (R-xx gates). Each new signal box carries Stop / Entry / TP1-3. The bot enters at market if every gate passes, including:
  - R/R ≥ 1.8 to TP2
  - minimum stop size and room
  - ADX ≥ 19 (adaptive, 19-35)
  - volume
  - 30 min after a stop-out before re-entering a flip
  - at most 2 legs per currency and 3 forex trades open at once
  - one re-entry per box after a trail stop
- **Settings:** 5min signals, 14 symbols:
  - futures CFDs: NAS100 (for MNQ) and SPX500 (for MES)
  - gold: XAUUSD
  - 11 forex pairs
  - Hard take profit at TP2.
  - Trail arms at +0.25R and trails 0.5R, replacing the hard stop.
  - Runs **any time** (`--anytime`), so the cfg's 09:30-15:45 entries and 16:15 flatten are off.

**WTA-Bot-OANDAv2**
- **Logic:** v1 plus the 10/28 backtest-review changes:
  - Entry needs a completed bar to close beyond the arrow bar's high (long) or low (short).
  - Skips a trade if the spread is more than 5% of the stop distance.
  - Lets winners run.
- **Settings:** 4h signals, same 14 symbols. Trail arms at +1R and trails 1R. Hard take profit at TP3. 4h before re-entering after a stop-out. Any time, holds overnight, no flatten.

**WTA-Bot-OANDAv3**
- **Logic:** v2 on a faster chart.
- **Settings:** 1h signals, same 14 symbols. Trail arms at +1R and trails 1R. Take profit at TP3. 1h before re-entering after a stop-out. Any time, no flatten.

**WTA-Bot-OANDAv4**
- **Logic:** v3's signals, traded flip-to-flip. A Buy signal opens a long that stays open until a Sell signal closes it and opens a short, and the reverse. A signal is only acted on within 1 bar.
- **Settings:** 1h signals, same 14 symbols. **No SL, TP or trail.** Any time, holds overnight.

## Price-action (EMA pullback) bots, built by ChatGPT

**PATrendTracer**
- **Logic:** Replaces the WTA engine with an EMA-pullback setup:
  - The 1h 200-EMA (and its slope) sets the trend.
  - On the 5min chart, price pulls back into the 20-EMA and prints a rejection candle.
  - The bot enters on a break of that candle's high or low.
  - The setup dies if a bar closes back through the 50-EMA, hits the stop, or 3 bars pass without a break.
  - An opposite setup never closes an open trade.
  - Stops trading a pair after 2 losses on it in a day.
- **Settings:** 5min signals, EURUSD, GBPUSD, USDJPY, USDCAD.
  - R/R ≥ 1.5 at submit.
  - Hard take profit at TP2 (2R), with the trail on (v1's +0.25R / 0.5R).
  - The cfg's 03:00-11:00 entries and 16:15 flatten are off because it runs **any time** (`--anytime`).

**PATrendTracerv2**
- **Logic:** Same setup as PATrendTracer.
- **Settings:** 1h signals, same 4 pairs. TP2 plus trail. Any time (`--anytime`).

**PATrendTracerv3**
- **Logic:** PATrendTracerv2's signals, traded flip-to-flip like WTA v4. Each new signal closes and reverses the position.
- **Settings:** 1h signals, same 4 pairs. **No SL, TP or trail.** Any time, holds overnight.

## Opening-range breakout bots

**ORB_Bot** (NY Open ORB)
- **Logic:** A port of the TradingView Pine strategy "MNQ ORB Momentum v2", run on the London and New York opens:
  - The first 15 min of each session set the range.
  - A 5min bar that closes beyond the range, on volume above 1.2× its 20-bar average, is the entry.
  - The stop is 1× ATR(14) from entry.
  - Up to 2 entries per pair per session.
  - An opposite break never closes an open trade.
- **Settings:** 5min signals, EURUSD, GBPUSD, USDJPY, EURJPY, GBPJPY.
  - London: range from 3:00, entries to 7:30.
  - NY: range from 9:30, entries to 14:00.
  - **No take profit.** The stop moves to breakeven at +0.5R, then trails 0.5R behind.
  - Runs `--anytime`, so the cfg's 16:00 flatten is off. Entries still only happen inside the two session windows.

**ORB_Botv2** (Asian Session ORB starting at the London Open)
- **Logic:** Breaks out of the Asian range at the London open, picked by Claude's backtest on OANDA forex data:
  - Range: 19:00-03:00 ET.
  - Only the first break per session, and only in the direction of the trend (the 288-bar EMA on 5min, about 1 day).
  - Skips the session if the range is missing more than 20% of its bars.
- **Settings:** 5min signals, entries 03:00-08:00, 1 entry per session.
  - Stop at the opposite edge of the range. Hard take profit at TP2 (2R).
  - Trail moves the stop to breakeven at +0.5R, then follows 0.5R behind.
  - **Flatten at 16:00.** Session hours on (no `--anytime`).

## Supertrend bots (flip-to-flip, no SL/TP)

All three:
- trade on the Supertrend indicator (ATR 10, multiplier 3) on the 1h chart
- open on a flip, then close and reverse on the next flip
- place **no SL, TP or trail** themselves
- run any time and hold overnight

**Supertrend**
- **Logic:** Trades TradingView Supertrend alerts sent by webhook (22 Buy/Sell alerts through ngrok). It ignores an alert more than 5 min old. It only trades when TradingView alerts arrive, so if the webhook or ngrok is down, it does nothing.
- **Settings:** 1h, 13 pairs: EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD, EURJPY, AUDJPY, GBPAUD, EURAUD, GBPJPY, CADCHF, AUDCHF.

**MDS-Supertrend**
- **Logic:** No webhooks. It scans OANDA's own 1h candles for flips, using a port of the MDS-Supertrend Pine script.
- **Settings:** 1h, 10 pairs: AUDNZD, GBPAUD, GBPJPY, CADJPY, USDJPY, CADCHF, AUDCHF, EURUSD, GBPUSD, AUDUSD.

**SuperTrendv2**
- **Logic:** No webhooks. It scans OANDA's 1h candles with a direct port of the open-source Pine Supertrend source code (hl2 source, ATR change on). On the shared pairs it takes the same flips as Supertrend, but it doesn't depend on TradingView.
- **Settings:** 1h, the same 13 pairs as Supertrend.
