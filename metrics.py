"""Bot-agnostic performance metrics over schema.TradeRecord / RejectionEvent.
Only CLOSED, non-dry-run trades count toward performance. Every function
returns plain dicts that serialise to JSON, and copes with zero trades."""
from collections import Counter, defaultdict
from statistics import mean, median


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(mean(xs), 3) if xs else None


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(median(xs), 3) if xs else None


def closed(trades):
    return [t for t in trades if t.status == 'closed' and t.pnl_usd is not None]


def kpis(trades):
    c = closed(trades)
    wins = [t for t in c if t.pnl_usd > 0]
    losses = [t for t in c if t.pnl_usd < 0]
    gross_win = sum(t.pnl_usd for t in wins)
    gross_loss = -sum(t.pnl_usd for t in losses)
    return {
        'closed': len(c),
        'open': sum(1 for t in trades if t.status == 'open'),
        'dry_run': sum(1 for t in trades if t.status == 'dry_run'),
        'wins': len(wins),
        'losses': len(losses),
        'win_rate': round(len(wins) / len(c), 3) if c else None,
        'pnl_usd': round(sum(t.pnl_usd for t in c), 2),
        'expectancy_r': _avg([t.pnl_r for t in c]),
        'expectancy_usd': round(sum(t.pnl_usd for t in c) / len(c), 2) if c else None,
        'avg_win_r': _avg([t.pnl_r for t in wins]),
        'avg_loss_r': _avg([t.pnl_r for t in losses]),
        'profit_factor': round(gross_win / gross_loss, 2) if gross_loss else None,
        'avg_mfe_r': _avg([t.mfe_r for t in c]),
    }


def daily_pnl(trades):
    """P&L per day (grouped by the day the trade OPENED) plus a running total."""
    by_day = defaultdict(lambda: {'pnl_usd': 0.0, 'trades': 0, 'wins': 0})
    for t in closed(trades):
        d = by_day[t.date]
        d['pnl_usd'] += t.pnl_usd
        d['trades'] += 1
        d['wins'] += t.pnl_usd > 0
    out, cum = [], 0.0
    for day in sorted(by_day):
        d = by_day[day]
        cum += d['pnl_usd']
        out.append({'date': day, 'pnl_usd': round(d['pnl_usd'], 2), 'trades': d['trades'],
                    'wins': d['wins'], 'cumulative_usd': round(cum, 2)})
    return out


def by_grade(trades):
    groups = defaultdict(list)
    for t in closed(trades):
        groups[t.grade or '?'].append(t)
    return [{'grade': g, 'trades': len(ts),
             'win_rate': round(sum(t.pnl_usd > 0 for t in ts) / len(ts), 3),
             'expectancy_r': _avg([t.pnl_r for t in ts]),
             'pnl_usd': round(sum(t.pnl_usd for t in ts), 2)}
            for g, ts in sorted(groups.items())]


def exit_mix(trades):
    groups = defaultdict(list)
    for t in closed(trades):
        groups[t.exit_reason or 'unknown'].append(t)
    return [{'exit_reason': k, 'count': len(ts), 'avg_r': _avg([t.pnl_r for t in ts]),
             'pnl_usd': round(sum(t.pnl_usd for t in ts), 2)}
            for k, ts in sorted(groups.items(), key=lambda kv: -len(kv[1]))]


def mfe_vs_r(trades):
    """Trail calibration: how much of the favourable excursion was kept."""
    pts = [{'trade_id': t.trade_id, 'symbol': t.symbol, 'mfe_r': t.mfe_r, 'pnl_r': t.pnl_r,
            'exit_reason': t.exit_reason}
           for t in closed(trades) if t.mfe_r is not None and t.pnl_r is not None]
    give_back = [p['mfe_r'] - p['pnl_r'] for p in pts]
    return {'points': pts, 'avg_mfe_r': _avg([p['mfe_r'] for p in pts]),
            'avg_pnl_r': _avg([p['pnl_r'] for p in pts]), 'avg_give_back_r': _avg(give_back)}


def execution(trades):
    """Fill quality over every sent order (open or closed, never dry-run)."""
    sent = [t for t in trades if t.status in ('open', 'closed')]
    return {
        'orders': len(sent),
        'avg_slippage_pips': _avg([t.slippage_pips for t in sent]),
        'max_slippage_pips': max((t.slippage_pips for t in sent if t.slippage_pips is not None), default=None),
        'avg_x': _avg([t.x for t in sent]),
        'median_x': _med([t.x for t in sent]),
        'avg_spread_pips': _avg([t.spread_pips for t in sent]),
        'avg_rr': _avg([t.rr for t in sent]),
        'rows': [{'trade_id': t.trade_id, 'date': t.date, 'time': t.open_time_et, 'symbol': t.symbol,
                  'slippage_pips': t.slippage_pips, 'x': t.x, 'spread_pips': t.spread_pips, 'rr': t.rr}
                 for t in sent],
    }


def rejections(events):
    counts = Counter(e.rule for e in events)
    by_rule = [{'rule': r, 'count': n,
                'symbols': dict(Counter(e.symbol for e in events if e.rule == r).most_common())}
               for r, n in counts.most_common()]
    return {'total': len(events), 'by_rule': by_rule,
            'recent': [e.to_dict() for e in sorted(events, key=lambda e: (e.date, e.time))[-50:]][::-1]}


def signals(sigs, limit=200):
    """Every signal/alert the bot saw and what became of it. 'rejected' means a
    rule blocked it at the last check; the bot may still take it later."""
    sigs = sorted(sigs, key=lambda s: (s.date, s.time))
    outcomes = Counter(s.outcome for s in sigs)
    by_symbol = defaultdict(Counter)
    for s in sigs:
        by_symbol[s.symbol][s.outcome] += 1
    traded = outcomes.get('traded', 0) + outcomes.get('dry_run', 0)
    return {'total': len(sigs), 'outcomes': dict(outcomes),
            'take_rate': round(traded / len(sigs), 3) if sigs else None,
            'by_symbol': [{'symbol': k, 'total': sum(v.values()), **v}
                          for k, v in sorted(by_symbol.items(), key=lambda kv: -sum(kv[1].values()))],
            'blocking_rules': dict(Counter(s.rule for s in sigs if s.outcome == 'rejected').most_common()),
            'recent': [s.to_dict() for s in sigs[-limit:]][::-1]}


def summary(trades, events, sigs=()):
    return {'kpis': kpis(trades), 'daily': daily_pnl(trades), 'by_grade': by_grade(trades),
            'exit_mix': exit_mix(trades), 'mfe_vs_r': mfe_vs_r(trades),
            'execution': execution(trades), 'rejections': rejections(events),
            'signals': signals(list(sigs))}
