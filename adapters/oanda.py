"""Adapters for WTA-Oanda\\WTA-Bot-OANDA.py and its v2 variant (OandaV2Adapter, at the
end): same formats, different file names.

Sources (all read-only):
  WTA-OANDA_trade_log_yymmdd.csv   headered, TRADE_LOG_FIELDS; TRADE + NOTE rows
  WTA-Bot-OANDA-YYYY-MM-DD.log     💓 heartbeats, ⏭️ skips with [R-xx], ✅ entries, 🔒 exits
  active_trades_oanda.json         open bot trades keyed by OANDA trade id
  WTA-Bot-OANDA.cfg                ONLY the non-secret keys listed in _cfg() are read
"""
import configparser
import csv
import json
import os
import re
import threading
import time
from datetime import datetime, timezone

try:
    import requests
except ImportError:                     # the rest of the dashboard still works
    requests = None

from schema import TradeRecord, RejectionEvent, HealthSnapshot, SignalEvent, now_et, NY
from .base import BotAdapter, fnum, process_running, read_log

SKIP = re.compile(r'^⏭️\s+(?P<sym>[^:]+): \[(?P<rule>[^\]]+)\] (?P<reason>.*)$', re.S)
DRY_SKIP = re.compile(r'^⏭️\s+(?P<sym>[^:]+): DRY RUN')
# 📦 EUR_USD: new SHORT box 2026-10-27 20:45 | Current Reading is ... | Stop Loss: 1.11322 ($6.70) | Entry: ...
BOX = re.compile(r'^📦 (?P<inst>\S+): new (?P<dir>LONG|SHORT) box (?P<key>[^|]+?) \| '
                 r'(?:Current Reading is (?P<reading>[^|]*?) \| )?(?P<levels>.*)$', re.S)
LEVEL = re.compile(r'(Stop Loss|Entry|Take Profit [123]): ([\d.,]+)(?: \(\$([\d,.]+)\))?')
ENTERED = re.compile(r'^✅ (?P<sym>[A-Z0-9]+): (?:LONG|SHORT) .*\(trade (?P<tid>[^)]+)\)')
# Supertrend only: 📡 EURUSD: SHORT signal, bar 2026-11-02 01:00, alert price 1.1
WEBHOOK = re.compile(r'^📡 (?P<sym>[A-Z0-9]+): (?P<dir>LONG|SHORT) signal, bar (?P<bar>.*), alert price (?P<price>\S+)')
ALREADY = re.compile(r'^⏭️\s+(?P<sym>[A-Z0-9]+): (?P<reason>already (?:LONG|SHORT).*)$')
LEVEL_KEYS = {'Stop Loss': 'stop', 'Entry': 'entry', 'Take Profit 1': 'tp1',
              'Take Profit 2': 'tp2', 'Take Profit 3': 'tp3'}
SLIP = re.compile(r'slip ([\d.]+)p vs quote')
TRADING = re.compile(r'Trading \d+ symbols: (.*)$')
# NOTE rows already carry these; their matching skip line would double-count.
NOTE_TAGS = ('R27-REJECT', 'R62-REJECT')

# Account balance / unrealized P&L: the dashboard's only broker call, a read-only GET
OANDA_HOSTS = {'practice': 'https://api-fxpractice.oanda.com', 'live': 'https://api-fxtrade.oanda.com'}
ACCOUNT_TTL_S = 30
ACCOUNT_TIMEOUT_S = 5
_account_cache = {}                     # account id -> (fetched at, result)
_account_lock = threading.Lock()


def _fetch_account(account_id, token, env):
    """GET /v3/accounts/{id}/summary. Returns only the figures shown; never the token."""
    host = OANDA_HOSTS.get(env)
    if not host:
        return {'error': f"unknown Environment '{env}'"}
    try:
        r = requests.get(f"{host}/v3/accounts/{account_id}/summary", timeout=ACCOUNT_TIMEOUT_S,
                         headers={'Authorization': f'Bearer {token}', 'Accept-Datetime-Format': 'RFC3339'})
    except requests.RequestException as e:
        return {'error': f"OANDA unreachable ({type(e).__name__})"}
    if r.status_code != 200:
        return {'error': f"OANDA HTTP {r.status_code}"}
    a = r.json().get('account', {})
    return {'balance': fnum(a.get('balance')), 'nav': fnum(a.get('NAV')),
            'unrealized_pl': fnum(a.get('unrealizedPL')), 'currency': a.get('currency') or '',
            'open_trade_count': a.get('openTradeCount')}


# Open-trade chart: the dashboard's second broker call (2026-11-10, on request), also a
# read-only GET — mid-price candles for an instrument a bot has an open trade on.
CANDLE_TTL_S = 60
GRANULARITIES = ('M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D')
INSTRUMENT = re.compile(r'^[A-Z0-9]{2,10}_[A-Z0-9]{2,10}$')
_candle_cache = {}                      # (instrument, granularity) -> (fetched at, count, candles)
_candle_lock = threading.Lock()
# ... and the trade's live stops (GET .../trades/{id}), added 2026-11-10 for the trailing-stop line
TRADE_TTL_S = 30
_trade_cache = {}                       # (account id, trade id) -> (fetched at, result)
_trade_lock = threading.Lock()


def _fetch_candles(instrument, granularity, count, token, env):
    """GET /v3/instruments/{instrument}/candles (mid prices). Times come back as New York
    wall-clock 'YYYY-MM-DD HH:MM:SS', like every other dashboard time. Never the token."""
    host = OANDA_HOSTS.get(env)
    if not host:
        return {'error': f"unknown Environment '{env}'"}
    try:
        r = requests.get(f"{host}/v3/instruments/{instrument}/candles", timeout=ACCOUNT_TIMEOUT_S,
                         params={'granularity': granularity, 'count': count, 'price': 'M'},
                         headers={'Authorization': f'Bearer {token}', 'Accept-Datetime-Format': 'RFC3339'})
    except requests.RequestException as e:
        return {'error': f"OANDA unreachable ({type(e).__name__})"}
    if r.status_code != 200:
        return {'error': f"OANDA HTTP {r.status_code}"}
    out = []
    for c in r.json().get('candles', []):
        m = c.get('mid') or {}
        utc = datetime.strptime(c['time'][:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc)
        t = utc.astimezone(NY).replace(tzinfo=None) if NY else utc.astimezone().replace(tzinfo=None)
        out.append({'t': t.strftime('%Y-%m-%d %H:%M:%S'), 'o': fnum(m.get('o')), 'h': fnum(m.get('h')),
                    'l': fnum(m.get('l')), 'c': fnum(m.get('c')), 'complete': bool(c.get('complete'))})
    return {'candles': out}


class OandaAdapter(BotAdapter):
    id = 'oanda'
    label = 'WTA-Bot OANDA'
    description = 'WTA Signal Engine with Claude WTA Rules logic integrated · Runs on 5min chart'
    broker = 'OANDA'
    script = 'WTA-Bot-OANDA.py'
    # file names — a variant of the same bot (v2) overrides these
    trade_log_prefix = 'WTA-OANDA_trade_log_'      # + yymmdd.csv
    log_prefix = 'WTA-Bot-OANDA-'                   # + YYYY-MM-DD.log
    cfg_files = ('WTA-Bot-OANDA.cfg',)              # read in order, later ones override
    active_file = 'active_trades_oanda.json'
    banner = re.compile(r'WTA-BOT OANDA — (\w+) — \[(.*?)\](?: on (\w+))?')

    def __init__(self, directory=r'C:\Projects\AI-Trading\WTA-Oanda'):
        self.dir = directory

    # ---------------------------------------------------------- files
    def _files(self, prefix, suffix, length):
        if not os.path.isdir(self.dir):
            return []
        return sorted(os.path.join(self.dir, f) for f in os.listdir(self.dir)
                      if f.startswith(prefix) and f.endswith(suffix) and len(f) == length)

    def trade_log_files(self):
        # same filter as the bot's TradeLog.files(): skips .bak / .tmp
        return self._files(self.trade_log_prefix, '.csv', len(self.trade_log_prefix) + 10)

    def log_files(self):
        return self._files(self.log_prefix, '.log', len(self.log_prefix) + 14)

    def _rows(self):
        rows = []
        for p in self.trade_log_files():
            try:
                with open(p, 'r', encoding='utf-8', newline='') as fh:
                    rows.extend(csv.DictReader(fh))
            except OSError:
                continue          # mid-replace by the bot; the next refresh gets it
        return rows

    def _cfg(self):
        """Non-secret settings only. Tokens and passwords are never read out."""
        cp = configparser.RawConfigParser(inline_comment_prefixes=(';',), strict=False)
        try:
            cp.read([os.path.join(self.dir, f) for f in self.cfg_files], encoding='utf-8')
        except configparser.Error:
            return {}
        g = lambda s, k, d='': cp.get(s, k, fallback=d).strip()   # noqa: E731
        b = lambda s, k: g(s, k).lower() in ('1', 'true', 'yes', 'on')  # noqa: E731
        return {'environment': g('OANDA', 'Environment', 'practice'),
                'heartbeat_min': fnum(g('OANDA', 'HeartbeatMinutes', '15')),
                'dry_run': b('Safety', 'DryRun'),
                'session_hours': b('Session', 'RestrictToSessionHours'),
                'symbols': [s.strip() for s in g('Trading', 'SymbolsToTrade').split(',') if s.strip()]}

    def account(self):
        """Live balance, NAV and unrealized P&L of this bot's own OANDA account, from one
        read-only GET .../summary, cached 30 s. The token (env OANDA_ACCESS_TOKEN, else
        AccessToken in v1's cfg) is read here on the server and is never returned or served."""
        if requests is None:
            return {'error': 'requests is not installed'}
        cp = configparser.RawConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        own = configparser.RawConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        try:
            cp.read([os.path.join(self.dir, f) for f in self.cfg_files], encoding='utf-8')
            own.read(os.path.join(self.dir, self.cfg_files[-1]), encoding='utf-8')
        except configparser.Error:
            return {'error': 'cfg unreadable'}
        unq = lambda v: (v or '').strip().strip('"\'').strip()   # noqa: E731  quoted values allowed
        # a variant's account must come from its own cfg, never v1's through the overlay
        account_id = unq(own.get('OANDA', 'AccountId', fallback=''))
        token = unq(os.environ.get('OANDA_ACCESS_TOKEN') or cp.get('OANDA', 'AccessToken', fallback=''))
        env = unq(cp.get('OANDA', 'Environment', fallback='practice')).lower()
        if not account_id:
            return {'error': f"no AccountId in {self.cfg_files[-1]}"}
        if not token:
            return {'error': 'no OANDA token'}
        with _account_lock:
            hit = _account_cache.get(account_id)
            if hit and time.time() - hit[0] < ACCOUNT_TTL_S:
                return hit[1]
        result = {**_fetch_account(account_id, token, env), 'account': account_id[-3:],
                  'as_of': now_et().strftime('%Y-%m-%d %H:%M:%S')}
        with _account_lock:
            _account_cache[account_id] = (time.time(), result)
        return result

    def trade_chart(self, trade_id):
        """Candles + levels for one of this bot's OPEN trades (active_trades file), for the
        candlestick chart on its tab. Only instruments the bot has open can be asked for, and
        the call is a read-only GET .../candles, cached 60 s per instrument and bar size."""
        try:
            with open(os.path.join(self.dir, self.active_file), 'r', encoding='utf-8') as fh:
                t = (json.load(fh) or {}).get(str(trade_id))
        except (OSError, ValueError):
            t = None
        if not t:
            return {'error': f"trade {trade_id} is not open"}
        instrument = (t.get('instrument') or '').upper()
        if not INSTRUMENT.match(instrument):
            return {'error': f"no OANDA instrument for trade {trade_id}"}
        cp = configparser.RawConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        try:
            cp.read([os.path.join(self.dir, f) for f in self.cfg_files], encoding='utf-8')
        except configparser.Error:
            return {'error': 'cfg unreadable'}
        unq = lambda v: (v or '').strip().strip('"\'').strip()   # noqa: E731
        gran = unq(t.get('granularity') or cp.get('Signals', 'Granularity', fallback='H1')).upper()
        if gran not in GRANULARITIES:
            gran = 'H1'
        step_min = {'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30, 'H1': 60, 'H4': 240, 'D': 1440}[gran]
        try:   # enough bars to show the entry, plus some lead-in
            since = (now_et() - datetime.strptime(t.get('opened_at', ''), '%Y-%m-%d %H:%M:%S')).total_seconds() / 60
        except ValueError:
            since = 0
        count = int(min(2000, max(150, since / step_min + 60)))
        key = (instrument, gran)
        with _candle_lock:
            hit = _candle_cache.get(key)
        if hit and time.time() - hit[0] < CANDLE_TTL_S and hit[1] >= count:
            data = hit[2]
        else:
            if requests is None:
                return {'error': 'requests is not installed'}
            token = unq(os.environ.get('OANDA_ACCESS_TOKEN') or cp.get('OANDA', 'AccessToken', fallback=''))
            if not token:
                return {'error': 'no OANDA token'}
            env = unq(cp.get('OANDA', 'Environment', fallback='practice')).lower()
            data = _fetch_candles(instrument, gran, count, token, env)
            if 'error' in data:
                return data
            with _candle_lock:
                _candle_cache[key] = (time.time(), count, data)
        candles = data['candles'][-count:]
        sym = t.get('wta_symbol') or instrument.replace('_', '')
        first = candles[0]['t'] if candles else ''
        flips = [{'t': f"{s.date} {s.time}", 'direction': s.direction, 'outcome': s.outcome}
                 for s in self.signals() if s.symbol in (sym, instrument) and f"{s.date} {s.time}" >= first]
        levels = {k: fnum(t.get(k)) for k in ('entry', 'stop_loss', 'tp1', 'tp2', 'tp3')}
        # Live stops: what OANDA holds on the trade now — the trailing stop's current price, and the
        # hard stop / take profit (a trail can cancel the hard stop, and stops can be attached outside
        # the bot). If it can't be read, the chart falls back to the bot's entry snapshot.
        live = self._live_trade(trade_id, cp, unq)
        if 'error' not in live:
            levels['stop_loss'] = live['stop_loss']
        return {'trade_id': str(trade_id), 'symbol': sym, 'instrument': instrument, 'granularity': gran,
                'direction': t.get('direction'), 'units': t.get('units'), 'opened_at': t.get('opened_at'),
                'levels': {k: v for k, v in levels.items() if v is not None}, 'live': live, 'signals': flips,
                'candles': candles, 'as_of': now_et().strftime('%Y-%m-%d %H:%M:%S')}

    def _live_trade(self, trade_id, cp, unq):
        """Read-only GET /v3/accounts/{own account}/trades/{id}, cached 30 s: the stop, take-profit
        and trailing-stop levels OANDA holds on the trade right now. Never the token."""
        own = configparser.RawConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        try:
            own.read(os.path.join(self.dir, self.cfg_files[-1]), encoding='utf-8')
        except configparser.Error:
            return {'error': 'cfg unreadable'}
        account_id = unq(own.get('OANDA', 'AccountId', fallback=''))   # trade ids are per account
        token = unq(os.environ.get('OANDA_ACCESS_TOKEN') or cp.get('OANDA', 'AccessToken', fallback=''))
        env = unq(cp.get('OANDA', 'Environment', fallback='practice')).lower()
        host = OANDA_HOSTS.get(env)
        if not (account_id and token and host and requests):
            return {'error': 'no account, token or environment'}
        key = (account_id, str(trade_id))
        with _trade_lock:
            hit = _trade_cache.get(key)
        if hit and time.time() - hit[0] < TRADE_TTL_S:
            return hit[1]
        try:
            r = requests.get(f"{host}/v3/accounts/{account_id}/trades/{trade_id}", timeout=ACCOUNT_TIMEOUT_S,
                             headers={'Authorization': f'Bearer {token}', 'Accept-Datetime-Format': 'RFC3339'})
            if r.status_code != 200:
                out = {'error': f"OANDA HTTP {r.status_code}"}
            else:
                tr = r.json().get('trade', {})
                sl, tp, ts = (tr.get(k) or {} for k in ('stopLossOrder', 'takeProfitOrder', 'trailingStopLossOrder'))
                out = {'stop_loss': fnum(sl.get('price')), 'take_profit': fnum(tp.get('price')),
                       'trailing_stop': fnum(ts.get('trailingStopValue')), 'trail_distance': fnum(ts.get('distance')),
                       'unrealized_pl': fnum(tr.get('unrealizedPL')), 'state': tr.get('state') or '',
                       'as_of': now_et().strftime('%Y-%m-%d %H:%M:%S')}
        except requests.RequestException as e:
            out = {'error': f"OANDA unreachable ({type(e).__name__})"}
        with _trade_lock:
            _trade_cache[key] = (time.time(), out)
        return out

    # ---------------------------------------------------------- records
    def trades(self):
        out = []
        for r in self._rows():
            if r.get('row_type') != 'TRADE':
                continue
            if r.get('dry_run'):
                status = 'dry_run'
            elif r.get('exit_time_et') or r.get('pnl_usd'):
                status = 'closed'
            else:
                status = 'open'
            slip = SLIP.search(r.get('notes') or '')
            trail = r.get('trail_armed')
            out.append(TradeRecord(
                bot=self.id, broker=self.broker, trade_id=r.get('trade_id') or '',
                symbol=r.get('wta_symbol') or '', instrument=r.get('instrument') or '',
                direction=r.get('direction') or '', date=r.get('date') or '',
                open_time_et=r.get('time_et') or '', close_time_et=r.get('exit_time_et') or '',
                status=status, grade=r.get('grade') or '', box=r.get('box') or '',
                planned_entry=fnum(r.get('planned_entry')), fill=fnum(r.get('actual_fill')),
                stop=fnum(r.get('stop_loss')), tp1=fnum(r.get('tp1')), tp2=fnum(r.get('tp2')),
                tp3=fnum(r.get('tp3')), exit_price=fnum(r.get('exit_price')),
                x=fnum(r.get('x')), rr=fnum(r.get('rr')), spread_pips=fnum(r.get('spread_pips')),
                slippage_pips=fnum(slip.group(1)) if slip else None, units=fnum(r.get('units')),
                risk_usd=fnum(r.get('risk_usd')), exit_reason=r.get('exit_reason') or '',
                pnl_usd=fnum(r.get('pnl_usd')), pnl_r=fnum(r.get('pnl_r')), mfe_r=fnum(r.get('mfe_r')),
                trail_armed=None if not trail else trail == 'yes',
                rule_tag=r.get('rule_tag') or '', notes=r.get('notes') or ''))
        return out

    def rejections(self):
        out = [RejectionEvent(bot=self.id, date=r.get('date') or '', time=r.get('time_et') or '',
                              symbol=r.get('wta_symbol') or '', rule=r.get('rule_tag') or '?',
                              reason=r.get('notes') or '', source='note-row')
               for r in self._rows() if r.get('row_type') == 'NOTE']
        for path in self.log_files():
            for ts, _lvl, msg in read_log(path):
                m = SKIP.match(msg)
                if not m or m.group('reason').startswith(NOTE_TAGS):
                    continue
                out.append(RejectionEvent(bot=self.id, date=ts.strftime('%Y-%m-%d'),
                                          time=ts.strftime('%H:%M:%S'), symbol=m.group('sym').strip(),
                                          rule=m.group('rule'), reason=m.group('reason'), source='log'))
        return out

    def signals(self):
        """Every 📦 new-box line is one signal. The bot logs it once per box (its box
        state survives restarts), carrying the levels exactly as the indicator labels
        them. What happened next is read from that symbol's lines until its next box:
        ✅ entry -> traded, DRY RUN skip -> dry_run, [R-xx] skips -> rejected/waiting."""
        out, live, seen, tf = [], {}, {}, ''
        for path in self.log_files():
            for ts, _lvl, msg in read_log(path):
                b = self.banner.search(msg)
                if b:
                    tf = b.group(3) or tf
                    continue
                m = BOX.match(msg)
                if m:
                    sym = m.group('inst').replace('_', '')
                    key = (sym, m.group('dir'), m.group('key').strip())
                    if key in seen:           # re-logged (timeframe switched back): same signal,
                        live[sym] = seen[key]  # and it is the active box again
                        continue
                    s = seen[key] = SignalEvent(bot=self.id, date=ts.strftime('%Y-%m-%d'), time=ts.strftime('%H:%M:%S'),
                                    symbol=sym, direction=m.group('dir'), bar_time=key[2], timeframe=tf,
                                    reading=(m.group('reading') or '').strip())
                    for label, price, usd in LEVEL.findall(m.group('levels')):
                        f = LEVEL_KEYS[label]
                        setattr(s, f, fnum(price.replace(',', '')))
                        if usd and f != 'entry':
                            setattr(s, f + '_usd', fnum(usd.replace(',', '')))
                    out.append(s)
                    live[sym] = s
                    continue
                if msg.startswith('📝 Logging to'):
                    tf = ''                   # a new run; its banner says the timeframe
                    continue
                e = ENTERED.match(msg)
                if e and e.group('sym') in live:
                    # a box can be traded more than once (R-44 re-entry, re-taken after a restart)
                    s = live[e.group('sym')]
                    tid = e.group('tid').strip()
                    s.outcome = 'traded'
                    s.trade_id = f"{s.trade_id}, {tid}" if s.trade_id else tid
                    continue
                d = DRY_SKIP.match(msg)
                if d and d.group('sym').strip() in live:
                    s = live[d.group('sym').strip()]
                    if s.outcome != 'traded':
                        s.outcome = 'dry_run'
                    continue
                k = SKIP.match(msg)
                if k and k.group('sym').strip() in live:
                    s = live[k.group('sym').strip()]
                    s.skips += 1
                    if s.outcome in ('traded', 'dry_run'):
                        continue              # later skips (e.g. R-15 after the exit) don't undo it
                    s.outcome, s.rule, s.reason = 'rejected', k.group('rule'), k.group('reason').strip()
        return out

    def health(self):
        cfg = self._cfg()
        h = HealthSnapshot(bot=self.id, broker=self.broker, label=self.label,
                           environment=cfg.get('environment', ''),
                           heartbeat_interval_min=cfg.get('heartbeat_min'),
                           dry_run=cfg.get('dry_run'),
                           session_mode='session hours' if cfg.get('session_hours') else 'any time',
                           symbols=cfg.get('symbols', []))
        h.process_running = process_running(self.script)

        records = [rec for p in self.log_files() for rec in read_log(p)]
        start = 0
        for i, (ts, lvl, msg) in enumerate(records):
            if msg.startswith('📝 Logging to'):
                start, h.last_start = i, ts
            if lvl in ('ERROR', 'CRITICAL'):
                h.last_error, h.last_error_time = msg.strip(), ts
            if msg.startswith('💓 alive'):
                h.last_heartbeat, h.heartbeat_text = ts, msg
        if records:
            h.last_log_line = records[-1][0]

        # this run's actual mode — CLI flags (--anytime / --dry-run) override the cfg
        run = records[start:]
        for ts, lvl, msg in run:
            if 'ANY-TIME MODE' in msg:
                h.session_mode = 'any time'
            b = self.banner.search(msg)
            if b:
                h.environment = b.group(1).lower()
                h.symbols = [s.strip().strip("'") for s in b.group(2).split(',') if s.strip()]
                h.timeframe = b.group(3) or ''
            t = TRADING.search(msg)
            if t:
                h.symbols = [s.strip() for s in t.group(1).split(',')]
            if lvl in ('WARNING', 'ERROR', 'CRITICAL'):
                h.warnings.append(f"{ts:%H:%M:%S} {msg.strip()}")
        # a heartbeat from THIS run is the truth about mode (CLI flags override the cfg)
        if h.last_heartbeat and h.last_start and h.last_heartbeat >= h.last_start:
            h.dry_run = 'DRY RUN' in h.heartbeat_text
            h.session_mode = 'any time' if 'ANY TIME' in h.heartbeat_text else 'session hours'
        h.warnings = h.warnings[-5:]

        try:
            with open(os.path.join(self.dir, self.active_file), 'r', encoding='utf-8') as fh:
                active = json.load(fh) or {}
        except (OSError, ValueError):
            active = {}
        h.open_trades = [{'trade_id': tid, 'symbol': t.get('wta_symbol') or t.get('instrument'),
                          'direction': t.get('direction'), 'units': t.get('units'),
                          # flip-to-flip bots store stop_loss as NaN (no stop) -> None
                          'entry': fnum(t.get('entry')), 'stop_loss': fnum(t.get('stop_loss')),
                          'risk_usd': fnum(t.get('risk_usd')), 'grade': t.get('grade'),
                          'trailing_armed': t.get('trailing_armed'), 'opened_at': t.get('opened_at')}
                         for tid, t in active.items()]
        return h


class OandaV2Adapter(OandaAdapter):
    """WTA-Oanda\\WTA-Bot-OANDAv2.py — v1 plus the 2026-10-28 changes (H4, any time, no
    flatten, 1R trail to TP3, CONFIRM and COST gates) on its own account. Same log and
    trade-log formats as v1; only the file names differ. Its cfg overlays v1's."""
    id = 'oanda-v2'
    label = 'WTA-Bot OANDA v2'
    description = 'WTA Signal Engine with Claude logic improvements applied · Runs on 4H chart'
    script = 'WTA-Bot-OANDAv2.py'
    trade_log_prefix = 'WTA-OANDAv2_trade_log_'
    log_prefix = 'WTA-Bot-OANDAv2-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'WTA-Bot-OANDAv2.cfg')
    active_file = 'active_trades_oanda_v2.json'
    banner = re.compile(r'WTA-BOT OANDA v2 — (\w+) — \[(.*?)\](?: on (\w+))?')


class PATrendTracerAdapter(OandaAdapter):
    """WTA-Oanda\\PATrendTracer.py — v1's machinery with a different signal: a 5-min
    EMA20/50 pullback in the H1 EMA200 trend, a stop-order style entry ([TRIGGER]), fixed
    TP2, no trail, no flips, a per-instrument day stop ([DAYLOSS]). Its own account.
    Same log and trade-log formats as v1; a 'box' is its setup bar."""
    id = 'pa-trend'
    label = 'PATrendTracer'
    description = 'ChatGPT MA crossing logic applied · Runs on 5min chart'
    script = 'PATrendTracer.py'
    trade_log_prefix = 'PATrendTracer_trade_log_'
    log_prefix = 'PATrendTracer-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'PATrendTracer.cfg')
    active_file = 'active_trades_pa_trend.json'
    banner = re.compile(r'PATRENDTRACER — (\w+) — \[(.*?)\](?: on (\w+))?')


class OrbBotAdapter(OandaAdapter):
    """WTA-Oanda\\ORB_Bot.py — v1's machinery with an opening-range-breakout signal for the
    London (03:00 ET) and NY (09:30 ET) opens on its own account. Same log and trade-log
    formats as v1; a 'box' is the breakout, keyed by session ('NY 2026-10-28 12:55 ET')."""
    id = 'orb'
    label = 'ORB_Bot'
    description = 'NY Open ORB - Executes London and NY ORB(s) · Based on TradingView Pine script · Runs on 5min chart · Fixed SL/TP'
    script = 'ORB_Bot.py'
    trade_log_prefix = 'ORB_Bot_trade_log_'
    log_prefix = 'ORB_Bot-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'ORB_Bot.cfg')
    active_file = 'active_trades_orb.json'
    banner = re.compile(r'ORB_BOT — (\w+) — \[(.*?)\](?: on (\w+))?')


class OrbBotV2Adapter(OandaAdapter):
    """WTA-Oanda\\ORB_Botv2.py — breaks the Asian range at the London open, stop at the range
    edge, TP 2R, flattened 16:00 ET; session hours on. Same formats as v1, its own files."""
    id = 'orb-v2'
    label = 'ORB_Botv2'
    description = ('Asian Session ORB starting @ London Open - Breaks the Asian range (19:00-03:00 ET) at the London open · Based on Claude backtest '
                   'on Oanda Forex data · Runs on 5min chart · SL at range edge, TP 2R, flat 16:00 ET')
    script = 'ORB_Botv2.py'
    trade_log_prefix = 'ORB_Botv2_trade_log_'
    log_prefix = 'ORB_Botv2-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'ORB_Botv2.cfg')
    active_file = 'active_trades_orb_v2.json'
    banner = re.compile(r'ORB_BOTv2 — (\w+) — \[(.*?)\](?: on (\w+))?')


class OandaV3Adapter(OandaAdapter):
    """WTA-Oanda\\WTA-Bot-OANDAv3.py — the v2 rules on H1, on its own account."""
    id = 'oanda-v3'
    label = 'WTA-Bot OANDA v3'
    description = 'WTA Signal Engine with Claude logic improvements applied · Runs on 1H chart · Fixed SL/TP'
    script = 'WTA-Bot-OANDAv3.py'
    trade_log_prefix = 'WTA-OANDAv3_trade_log_'
    log_prefix = 'WTA-Bot-OANDAv3-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'WTA-Bot-OANDAv3.cfg')
    active_file = 'active_trades_oanda_v3.json'
    banner = re.compile(r'WTA-BOT OANDA v3 — (\w+) — \[(.*?)\](?: on (\w+))?')


class OandaV4Adapter(OandaAdapter):
    """WTA-Oanda\\WTA-Bot-OANDAv4.py — H1, signal-only: no stop or TP, so its trades carry
    no risk and pnl_r stays empty. Compare it in dollars, not R."""
    id = 'oanda-v4'
    label = 'WTA-Bot OANDA v4'
    description = 'WTA Signal Engine with Claude logic improvements applied · Runs on 1H chart · No SL/TP'
    script = 'WTA-Bot-OANDAv4.py'
    trade_log_prefix = 'WTA-OANDAv4_trade_log_'
    log_prefix = 'WTA-Bot-OANDAv4-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'WTA-Bot-OANDAv4.cfg')
    active_file = 'active_trades_oanda_v4.json'
    banner = re.compile(r'WTA-BOT OANDA v4 — (\w+) — \[(.*?)\](?: on (\w+))?')


class PATrendTracerV2Adapter(OandaAdapter):
    """WTA-Oanda\\PATrendTracerv2.py — PATrendTracer on H1, on its own account."""
    id = 'pa-trend-v2'
    label = 'PATrendTracer v2'
    description = 'ChatGPT MA crossing logic applied · Runs on 1H chart · Fixed SL/TP'
    script = 'PATrendTracerv2.py'
    trade_log_prefix = 'PATrendTracerv2_trade_log_'
    log_prefix = 'PATrendTracerv2-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'PATrendTracerv2.cfg')
    active_file = 'active_trades_pa_trend_v2.json'
    banner = re.compile(r'PATRENDTRACERv2 — (\w+) — \[(.*?)\](?: on (\w+))?')


class PATrendTracerV3Adapter(OandaAdapter):
    """WTA-Oanda\\PATrendTracerv3.py — PATrendTracer on H1, signal-only: no stop or TP, so
    its trades carry no risk and pnl_r stays empty. Compare it in dollars, not R."""
    id = 'pa-trend-v3'
    label = 'PATrendTracer v3'
    description = 'ChatGPT MA crossing logic applied · Runs on 1H chart · No SL/TP'
    script = 'PATrendTracerv3.py'
    trade_log_prefix = 'PATrendTracerv3_trade_log_'
    log_prefix = 'PATrendTracerv3-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'PATrendTracerv3.cfg')
    active_file = 'active_trades_pa_trend_v3.json'
    banner = re.compile(r'PATRENDTRACERv3 — (\w+) — \[(.*?)\](?: on (\w+))?')


class SupertrendAdapter(OandaAdapter):
    """WTA-Oanda\\Supertrend.py — v1's files and trade log, but its signals are TradingView
    webhooks: 📡 lines with no levels, not 📦 boxes. No session hours, it waits for alerts."""
    id = 'supertrend'
    label = 'Supertrend'
    description = 'Executes on Supertrend Indicator alerts from TradingView webhooks · Runs on 1H chart · No SL/TP'
    script = 'Supertrend.py'
    trade_log_prefix = 'Supertrend_trade_log_'
    log_prefix = 'Supertrend-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'Supertrend.cfg')
    active_file = 'active_trades_supertrend.json'
    banner = re.compile(r'SUPERTREND — (\w+) — \[(.*?)\](?: on (\w+))?')

    def signals(self):
        """Every 📡 line is one signal. The next line for that symbol says what became of it."""
        out, live, tf = [], {}, ''
        for path in self.log_files():
            for ts, _lvl, msg in read_log(path):
                b = self.banner.search(msg)
                if b:
                    tf = b.group(3) or tf
                    continue
                m = WEBHOOK.match(msg)
                if m:
                    s = SignalEvent(bot=self.id, date=ts.strftime('%Y-%m-%d'), time=ts.strftime('%H:%M:%S'),
                                    symbol=m.group('sym'), direction=m.group('dir'),
                                    bar_time=m.group('bar').strip(), timeframe=tf, entry=fnum(m.group('price')))
                    out.append(s)
                    live[s.symbol] = s
                    continue
                e = ENTERED.match(msg)
                if e and e.group('sym') in live:
                    s = live[e.group('sym')]
                    s.outcome, s.trade_id = 'traded', e.group('tid').strip()
                    continue
                d = DRY_SKIP.match(msg)
                if d and d.group('sym').strip() in live:
                    live[d.group('sym').strip()].outcome = 'dry_run'
                    continue
                a = ALREADY.match(msg)
                if a and a.group('sym') in live:
                    s = live[a.group('sym')]
                    s.outcome, s.rule, s.reason = 'rejected', 'ALREADY', a.group('reason').strip()
        return out

    def health(self):
        h = super().health()
        h.session_mode = 'webhook'
        return h


class MdsSupertrendAdapter(SupertrendAdapter):
    """WTA-Oanda\\MDS-Supertrend.py — Supertrend.py's execution, but it finds the flips itself
    by scanning OANDA's H1 candles instead of waiting for webhooks. Its flips go through
    Supertrend's accept(), so they are the same 📡 lines."""
    id = 'mds-supertrend'
    label = 'MDS-Supertrend'
    description = ('Executes on MDS-Supertrend alerts · MDS-Supertrend created MDS-Supertrend Pinescript · '
                   'Runs on 1H chart · No SL/TP')
    script = 'MDS-Supertrend.py'
    trade_log_prefix = 'MDS-Supertrend_trade_log_'
    log_prefix = 'MDS-Supertrend-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'MDS-Supertrend.cfg')
    active_file = 'active_trades_mds_supertrend.json'
    banner = re.compile(r'MDS-SUPERTREND — (\w+) — \[(.*?)\](?: on (\w+))?')

    def health(self):
        h = super().health()
        h.session_mode = 'H1 candle scan'
        return h


class SuperTrendV2Adapter(MdsSupertrendAdapter):
    """WTA-Oanda\\SuperTrendv2.py — like MDS-Supertrend, it finds flips on OANDA's H1 candles
    (SuperTrend_Signal_Engine.py, a port of supertrend_open_source.txt) and trades them through
    Supertrend.py's accept(), so its signals are the same 📡 lines."""
    id = 'supertrend-v2'
    label = 'SuperTrendv2'
    description = ('Executes on Supertrend Signal Engine created from Pinescript source code · '
                   'Runs on 1H chart · No SL/TP')
    script = 'SuperTrendv2.py'
    trade_log_prefix = 'SuperTrendv2_trade_log_'
    log_prefix = 'SuperTrendv2-'
    cfg_files = ('WTA-Bot-OANDA.cfg', 'SuperTrendv2.cfg')
    active_file = 'active_trades_supertrend_v2.json'
    banner = re.compile(r'SUPERTRENDv2 — (\w+) — \[(.*?)\](?: on (\w+))?')
