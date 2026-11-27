# OANDA Bot Performance Dashboard

A read-only page for QA and performance tracking of the WTA trading bots across brokers.

- **Run:** `OANDA-Dashboard.bat`, or `python app.py` from `C:\Projects\b-team\ibkr_mcp_server\venv`.
  Open <http://127.0.0.1:5050>. The page refreshes itself every 30 s.
- **Port 5050.** Port 5001 is `OptionAIAgent\market_tracker` and 5002 is `C:\Projects\AI-Trading\PMD`.
- **Tests:** `python -m unittest discover -s tests`. They use synthetic data in a temp folder and never touch a bot folder.

## Read-only by construction

- The dashboard has no order code and imports nothing from the bots.
- It opens every file for reading only and exposes only GET routes. It binds to 127.0.0.1.
- **Its one broker call** (added 2026-11-04, on request) is OANDA's read-only
  `GET /v3/accounts/{id}/summary`, for each bot's Account balance and Unrealized P&L
  (`OandaAdapter.account()`).
  - It uses the OANDA token from `OANDA_ACCESS_TOKEN`, else `AccessToken` in `WTA-Bot-OANDA.cfg`.
    The token is read on the server for that request only, and is never returned, served or logged.
  - The account id comes from the bot's **own** cfg only, never v1's through the overlay.
  - Results are cached for 30 s per account, and the calls run in parallel with a 5 s timeout.
    If a call fails, its cells show "—" with the reason on hover.
- **Its second broker call** (added 2026-11-10, on request) is OANDA's read-only
  `GET /v3/instruments/{instrument}/candles` (mid prices), for the **Open trade chart** on each bot tab
  (`OandaAdapter.trade_chart()`, route `/api/bot/<id>/chart/<trade_id>`).
  - It only fetches an instrument the bot has an **open** trade on, from its `active_trades` file.
  - It uses the trade's own bar size (M5, H1, H4…) and the same server-side token rules as above.
  - Results are cached for 60 s per instrument and bar size. Candle times are converted to New York time.
  - It also reads the trade itself, with read-only `GET /v3/accounts/{own account}/trades/{id}`, cached for 30 s. That gives the live **trailing stop** (orange "Trail" line), the hard stop and OANDA's take-profit as they stand now. This includes stops attached outside the bot, and drops a hard stop that a trail cancelled. If that read fails, the chart falls back to the bot's entry snapshot and says so.
  - The chart is drawn with TradingView Lightweight Charts 4.1.3 from cdn.jsdelivr.net. It shows the entry, stop and TP lines, an arrow on the entry bar, and grey L/S dots on the bot's signal flips.
- Otherwise, from a bot's `.cfg` it reads only the non-secret keys listed in that adapter's `_cfg()`.
  The email app password is never read.
- It never writes into a bot's folder, and it doesn't touch the WTA-TV manual-trading report
  pipeline (`send_daily_wta_report.py`, `wta_daily_pnl_strip.py`, `WTA-TV_trade_log.csv`).

## Layout

| File | Role |
|------|------|
| `schema.py` | Common records: `TradeRecord`, `RejectionEvent`, `SignalEvent`, `HealthSnapshot` |
| `metrics.py` | Bot-agnostic metrics: KPIs, daily/cumulative P&L, by grade, exit mix, MFE vs R, execution, rejections |
| `adapters/base.py` | `BotAdapter` interface + shared helpers (`fnum`, `process_running`, `read_log`) |
| `adapters/oanda.py` | `WTA-Oanda\WTA-Bot-OANDA.py` adapter, plus one subclass each for `WTA-Bot-OANDAv2/v3/v4.py`, `PATrendTracer.py`, `PATrendTracerv2/v3.py`, `ORB_Bot.py`, `ORB_Botv2.py` and `Supertrend.py`: all are built on v1, so they share its formats and differ only in file names, with their cfg overlaid on v1's. ORB_Bot's box key carries its session (`NY 2026-10-28 12:55 ET`). `SupertrendAdapter` reads `📡` webhook lines as its signals, which have no levels. `MdsSupertrendAdapter` (`MDS-Supertrend.py`) reuses it: that bot scans OANDA's H1 candles for flips and logs them through Supertrend's code, as the same `📡` lines. `SuperTrendV2Adapter` (`SuperTrendv2.py`) subclasses that one: it scans the same H1 candles with `SuperTrend_Signal_Engine.py` (a port of `supertrend_open_source.txt`) and logs its flips the same way. The signal-only bots (v4, PATrendTracer v3, Supertrend) have no stop, so they have no R: compare them in dollars |
| `adapters/__init__.py` | **Registry**: the `BOTS` list |
| `app.py` | Flask: `/`, `/api/bots` (comparison), `/api/bot/<id>` (full detail) |
| `index.html` | The page: Chart.js from cdnjs, no build step. An **Overview** tab holds the comparison table, and each bot has its own tab (`#<bot id>` in the URL, e.g. `/#oanda-v2`) |

## Metric definitions

- **Time:** every time is New York time (`America/New_York`: EST, UTC-5, or EDT, UTC-4 in summer), shown on a 12-hour clock.
  - The server's clock is `schema.now_et()`, never `datetime.now()`.
  - The bots log the machine's local time, and this machine runs on Eastern time.
  - The page converts any `HH:MM[:SS]` to 12-hour with `t12()` in `index.html`. Ids and sort keys keep the raw 24-hour text.

- **Performance** counts closed, non-dry-run trades only. Open and dry-run trades are counted separately.
- **Win:** `pnl_usd > 0`.
- **Expectancy R:** the mean of `pnl_r`.
- **Profit factor:** gross wins ÷ gross losses.
- **Daily P&L** is grouped by the day the trade was **opened**. The OANDA log stores the exit time (HH:MM ET) but not the exit date.
- **MFE vs realised R:** each closed trade's peak favourable excursion against what it kept. On the chart, the dashed line is "kept everything". Give-back = MFE − realised.
- **Rejections:** every log skip line that carries a `[rule]` tag, plus every trade-log `NOTE` row (`R27-REJECT`, `R62-REJECT`).
  - The bot also writes a skip line for each NOTE. Those lines are dropped so nothing is counted twice.
  - Dry-run "would trade" lines have no rule tag, so they aren't rejections.
- **Execution:**
  - Slippage is parsed from the bot's `slip X.Xp vs quote` note: the fill vs the quote used for sizing.
  - `x`, spread and R/R are the values at submit.
- **Signals / alerts:** every new WTA box the bot sees, traded or not. For OANDA each one is a `📦 … new LONG|SHORT box` log line. The bot logs that line once per box, carrying the Stop Loss / Entry / TP1-3 exactly as the indicator labels them. The outcome comes from that symbol's lines until its next box:
  - **Taken:** a `✅` entry. A box can produce more than one trade (an R-44 re-entry, or re-taken after a restart), so every trade id is listed.
  - **Dry run:** a `DRY RUN — would …` skip.
  - **Blocked:** the latest `[R-xx]` skip. The bot re-checks every bar while the box is current, so a blocked signal can still turn into Taken.
  - **Waiting:** nothing logged against it yet.
  - A box re-logged with the same symbol, direction and bar (after a timeframe switch) is the same signal, not a new one.
  - "NEW" marks signals newer than the newest one this browser had seen before the page loaded (`localStorage`, per bot).
- **Health status:**
  - `stopped`: no process has the bot script on its command line.
  - `stale`: the process is up, but the last heartbeat is more than 2× the interval old.
  - `running`: the process is up and the heartbeat is recent.
  - Mode (any time vs session hours, dry run) comes from the **latest run's heartbeat**, because CLI flags such as `--anytime` override the cfg. It falls back to the cfg until the first heartbeat.

## Adding a bot

1. Create `adapters/<bot>.py` with a subclass of `BotAdapter` that sets `id`, `label` and `broker`. Implement:
   - `trades()` → `list[TradeRecord]`. Set `status` to `open`, `closed` or `dry_run`. `pnl_r` must be P&L ÷ the risk at entry, the same for every broker, so expectancy compares fairly. Leave any field the bot doesn't log as `None`, not 0.
   - `rejections()` → `list[RejectionEvent]`, with `rule` set to the bot's rule tag (`R-10`, `R27-REJECT`, …).
   - `signals()` → `list[SignalEvent]` (optional; the base class returns `[]`). One per new signal/alert, with its levels and `outcome` (`traded`, `dry_run`, `rejected`, `waiting`).
   - `health()` → `HealthSnapshot`. `process_running(script_name)` and `read_log(path)` in `base.py` cover the usual cases, provided the bot uses Python's default log format.
2. Append an instance to `BOTS` in `adapters/__init__.py`.
3. Add a synthetic-data test under `tests/`, modelled on `tests/test_oanda_adapter.py`.
4. Restart the app. The bot gets a tab and a row in the "All bots" comparison table, with no change to `index.html`.

If an adapter raises an error, its row shows the error and the other bots keep rendering.

### Notes for the planned adapters

- **IBKR (`WTA-Bot.py` / `WTA-Botv2.py`)** and **MT5 (`WTA-Bot-MT5.py`)** live in `WTA-TV-Indicator\programs\`.
  - Check each one's trade-log columns and log icons before writing the adapter.
  - Map its R-xx skip tags onto `RejectionEvent.rule` unchanged, so rule counts line up across brokers.
- **Futures bots:** `slippage_pips` and `spread_pips` should be in **ticks**. Say so in the adapter.

## Themes

The **Theme** button in the header switches between eight themes. Your choice is saved in this browser's `localStorage`, so it stays read-only and nothing is posted to the server.

- **Dark:**
  - Dark Trader (PMD) is the default.
  - Amber Terminal, Exchange Dark and Chart Navy are new.
  - Modern Tech (PMD).
  - Midnight Pro.
- **Light:** Professional (PMD) and Slate (PMD).

Every theme sets the same CSS token contract (`--page`, `--surface`, `--ink`, `--accent`, `--pos`, `--neg`, `--font`, …) on `html[data-theme=...]`. The charts read those tokens when they are drawn and redraw on a theme switch.

To add a theme:
1. Add a `html[data-theme="key"] { … }` block that sets every token.
2. Add an entry to `THEMES` in `index.html`.
