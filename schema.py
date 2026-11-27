"""Common records every bot adapter produces, so every broker's bot is measured
the same way. Adapters translate their bot's own files into these; the metrics
and the web views only ever see these types.

All times are timezone-naive New York time (America/New_York: EST, UTC-5 / EDT, UTC-4).
The bots log the machine's local time, and this machine runs on Eastern time.
The dashboard's own clock is now_et(), never datetime.now(), so it stays on New York time
even if the machine's time zone is changed.
"""
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional

try:
    from zoneinfo import ZoneInfo
    NY = ZoneInfo('America/New_York')
except Exception:                       # no tz database: fall back to the machine clock (Eastern here)
    NY = None


def now_et():
    """Current New York wall-clock time, timezone-naive like every other dashboard time."""
    return datetime.now(NY).replace(tzinfo=None) if NY else datetime.now()


@dataclass
class TradeRecord:
    bot: str                         # registry id, e.g. 'oanda'
    broker: str                      # 'OANDA', 'IBKR', 'MT5', ...
    trade_id: str
    symbol: str                      # WTA ticker (EURUSD, MNQ)
    instrument: str                  # broker instrument (EUR_USD, NAS100_USD)
    direction: str                   # LONG | SHORT
    date: str                        # YYYY-MM-DD the trade was OPENED (bot's local date)
    open_time_et: str = ''           # HH:MM ET
    close_time_et: str = ''          # HH:MM ET, blank while open
    status: str = 'open'             # open | closed | dry_run
    grade: str = ''                  # R-59 A / B / C
    box: str = ''
    planned_entry: Optional[float] = None
    fill: Optional[float] = None
    stop: Optional[float] = None
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    tp3: Optional[float] = None
    exit_price: Optional[float] = None
    x: Optional[float] = None        # entry location in the box at submit
    rr: Optional[float] = None       # R/R at submit
    spread_pips: Optional[float] = None
    slippage_pips: Optional[float] = None   # fill vs the quote used to size
    units: Optional[float] = None
    risk_usd: Optional[float] = None
    exit_reason: str = ''
    pnl_usd: Optional[float] = None
    pnl_r: Optional[float] = None
    mfe_r: Optional[float] = None
    trail_armed: Optional[bool] = None
    rule_tag: str = ''               # e.g. R-44 for a re-entry
    notes: str = ''

    def to_dict(self):
        return asdict(self)


@dataclass
class RejectionEvent:
    bot: str
    date: str                        # YYYY-MM-DD
    time: str                        # HH:MM[:SS], the source's own clock
    symbol: str
    rule: str                        # R-11, R27-REJECT, SIZE, MARGIN, ...
    reason: str
    source: str                      # 'log' (skip line) | 'note-row' (trade-log NOTE)

    def to_dict(self):
        return asdict(self)


@dataclass
class SignalEvent:
    """One new WTA signal (a new box / arrow), whether or not it was traded —
    the plan exactly as the indicator draws it, plus what the bot did with it."""
    bot: str
    date: str                        # YYYY-MM-DD the bot first saw it (bot's local clock)
    time: str                        # HH:MM:SS, same clock
    symbol: str                      # WTA ticker (EURUSD)
    direction: str                   # LONG | SHORT
    bar_time: str = ''               # the arrow bar, as the bot keys the box
    timeframe: str = ''              # M1, M5, ... of the run that saw it
    reading: str = ''                # banner: 'Strong Down Trend', 'Neutral', ...
    stop: Optional[float] = None
    entry: Optional[float] = None
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    tp3: Optional[float] = None
    stop_usd: Optional[float] = None  # $ from Entry at the bot's size, as the chart labels show
    tp1_usd: Optional[float] = None
    tp2_usd: Optional[float] = None
    tp3_usd: Optional[float] = None
    outcome: str = 'waiting'         # traded | dry_run | rejected | waiting
    trade_id: str = ''
    rule: str = ''                   # latest rule that blocked it
    reason: str = ''
    skips: int = 0                   # skip lines logged against this signal

    def to_dict(self):
        return asdict(self)


@dataclass
class HealthSnapshot:
    bot: str
    broker: str
    label: str
    environment: str = ''            # practice | live | paper
    process_running: Optional[bool] = None
    last_heartbeat: Optional[datetime] = None   # local machine time
    heartbeat_text: str = ''
    heartbeat_interval_min: Optional[float] = None
    last_log_line: Optional[datetime] = None
    last_error: str = ''
    last_error_time: Optional[datetime] = None
    last_start: Optional[datetime] = None
    session_mode: str = ''           # 'session hours' | 'any time'
    timeframe: str = ''              # signal bar size, e.g. M5
    dry_run: Optional[bool] = None
    open_trades: list = field(default_factory=list)   # [{trade_id, symbol, direction, entry, ...}]
    symbols: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def to_dict(self, now=None):
        now = now or now_et()
        d = asdict(self)
        for k in ('last_heartbeat', 'last_log_line', 'last_error_time', 'last_start'):
            v = getattr(self, k)
            d[k] = v.strftime('%Y-%m-%d %H:%M:%S') if v else None
        d['heartbeat_age_min'] = (round((now - self.last_heartbeat).total_seconds() / 60, 1)
                                  if self.last_heartbeat else None)
        d['status'] = self.status(now)
        return d

    def status(self, now):
        """running | stale | stopped | unknown — the process check wins over the
        heartbeat, because a bot can be up but between heartbeats."""
        if self.process_running is False:
            return 'stopped'
        if self.last_heartbeat and self.heartbeat_interval_min:
            age = (now - self.last_heartbeat).total_seconds() / 60
            if age > 2 * self.heartbeat_interval_min + 1:
                return 'stale'
        if self.process_running:
            return 'running'
        return 'unknown'
