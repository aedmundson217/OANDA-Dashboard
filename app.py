"""OANDA Bot Performance Dashboard — read-only QA and performance view over the WTA bots' logs
and state files. It serves only GET routes and holds no order code: it cannot place,
modify or close an order. Its broker calls are two read-only OANDA GETs, made on the server:
the account summary (balance, unrealized P&L) and candles for the open-trade charts. The token
never reaches the page.

    python app.py            -> http://127.0.0.1:5050
"""
import math
import os
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, jsonify, send_from_directory, abort
from flask.json.provider import DefaultJSONProvider

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import metrics                      # noqa: E402
from schema import now_et           # noqa: E402
from adapters import BOTS, BY_ID    # noqa: E402

HOST, PORT = '127.0.0.1', 5050      # 5001 market_tracker, 5002 PMD
HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)


def _finite(o):
    """NaN/Infinity are not JSON: the browser's JSON.parse rejects the whole payload."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


class _FiniteJSON(DefaultJSONProvider):
    def dumps(self, obj, **kw):
        return super().dumps(_finite(obj), **kw)


app.json = _FiniteJSON(app)


def _account(bot):
    try:
        return bot.account()
    except Exception as e:          # no balance is better than no dashboard
        return {'error': f"{type(e).__name__}: {e}"}


def _bot_payload(bot):
    trades, events = bot.trades(), bot.rejections()
    return {'id': bot.id, 'label': bot.label, 'description': bot.description, 'broker': bot.broker,
            'account': _account(bot), 'health': bot.health().to_dict(), 'summary': metrics.summary(trades, events, bot.signals()),
            'trades': [t.to_dict() for t in sorted(trades, key=lambda t: (t.date, t.open_time_et), reverse=True)]}


def _safe(fn, bot):
    try:
        return fn(bot)
    except Exception as e:          # one broken adapter must not blank the dashboard
        return {'id': bot.id, 'label': bot.label, 'description': bot.description, 'broker': bot.broker,
                'error': f"{type(e).__name__}: {e}", 'trace': traceback.format_exc()}


@app.get('/')
def index():
    return send_from_directory(HERE, 'index.html')


@app.get('/api/bots')
def bots():
    """All bots: health + headline KPIs + account, for the comparison table."""
    with ThreadPoolExecutor(max_workers=8) as ex:     # one slow OANDA call must not stack up
        accounts = dict(zip((b.id for b in BOTS), ex.map(_account, BOTS)))

    def row(b):
        k = metrics.kpis(b.trades())
        return {'id': b.id, 'label': b.label, 'description': b.description, 'broker': b.broker,
                'account': accounts[b.id], 'health': b.health().to_dict(), 'kpis': k,
                'rejections': len(b.rejections()), 'signals': len(b.signals())}
    return jsonify({'generated': now_et().strftime('%Y-%m-%d %H:%M:%S'),
                    'bots': [_safe(row, b) for b in BOTS]})


@app.get('/api/bot/<bot_id>')
def bot(bot_id):
    b = BY_ID.get(bot_id) or abort(404)
    return jsonify({'generated': now_et().strftime('%Y-%m-%d %H:%M:%S'), **_safe(_bot_payload, b)})


@app.get('/api/bot/<bot_id>/chart/<trade_id>')
def trade_chart(bot_id, trade_id):
    """Candles + levels for one of the bot's open trades (read-only OANDA candles)."""
    b = BY_ID.get(bot_id) or abort(404)
    if not hasattr(b, 'trade_chart') or not trade_id.isdigit():
        abort(404)
    try:
        return jsonify(b.trade_chart(trade_id))
    except Exception as e:
        return jsonify({'error': f"{type(e).__name__}: {e}"})


if __name__ == '__main__':
    print(f"OANDA Bot Performance Dashboard (read-only) on http://{HOST}:{PORT}  — bots: {', '.join(b.id for b in BOTS)}")
    app.run(host=HOST, port=PORT, debug=False)
