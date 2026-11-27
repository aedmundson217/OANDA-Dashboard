"""What every bot adapter must provide. See README.md, "Adding a bot"."""
import os
import re
from datetime import datetime

try:
    import psutil
except ImportError:                     # the dashboard still works; 'running' shows unknown
    psutil = None


class BotAdapter:
    id = ''          # short registry id, used in URLs: /api/bot/<id>/...
    label = ''       # display name
    description = '' # what makes this bot different, shown beside its name
    broker = ''

    def trades(self):
        """-> list[schema.TradeRecord], every trade the bot has logged (open, closed, dry-run)."""
        raise NotImplementedError

    def rejections(self):
        """-> list[schema.RejectionEvent], every rule rejection the bot has logged."""
        raise NotImplementedError

    def health(self):
        """-> schema.HealthSnapshot for right now."""
        raise NotImplementedError

    def signals(self):
        """-> list[schema.SignalEvent], every new signal/alert the bot saw, traded
        or not. Optional: a bot that doesn't log its signals returns []."""
        return []

    def account(self):
        """-> {'balance', 'nav', 'unrealized_pl', 'currency', 'open_trade_count', 'as_of'}
        for the bot's own broker account, or {'error': ...}. Optional: None = not available."""
        return None


# ------------------------------------------------------------------ helpers
def fnum(v):
    """'1.08345' -> 1.08345; '' / 'nan' / junk -> None."""
    if v is None:
        return None
    try:
        f = float(str(v).strip().lstrip('+') or 'nan')
    except ValueError:
        return None
    return None if f != f else f


def process_running(script_name):
    """True/False if a python process runs script_name (matched on the file name, so
    'Supertrend.py' does not match 'MDS-Supertrend.py'); None when psutil is unavailable."""
    if psutil is None:
        return None
    needle = script_name.lower()
    for p in psutil.process_iter(['name']):
        try:
            # cmdline is slow to read on Windows, so only ask python processes for it
            if not (p.info.get('name') or '').lower().startswith('python'):
                continue
            if any(os.path.basename(str(a)).lower() == needle for a in (p.cmdline() or [])):
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return False


# Python logging's default "%(asctime)s - %(levelname)s - %(message)s"
LOG_LINE = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ - ([A-Z]+) -(?: (.*))?$')

_cache = {}


def read_log(path):
    """[(datetime, level, message)] — continuation lines are folded into the
    record they belong to. Re-parsed only when the file changes. Read-only."""
    try:
        st = os.stat(path)
    except OSError:
        return []
    key = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    records = []
    with open(path, 'r', encoding='utf-8', errors='replace') as fh:
        for raw in fh:
            line = raw.rstrip('\r\n')
            m = LOG_LINE.match(line)
            if m:
                records.append([datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S'),
                                m.group(2), m.group(3) or ''])
            elif records and line.strip():
                prev = records[-1]
                prev[2] = (prev[2] + '\n' + line) if prev[2].strip() else line
    records = [tuple(r) for r in records]
    _cache[path] = (key, records)
    return records
