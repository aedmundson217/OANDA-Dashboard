"""Synthetic-data checks for the OANDA adapter + metrics. Builds a throwaway
bot folder in a temp dir — never touches WTA-Oanda.

    python -m unittest discover -s tests
"""
import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import metrics                                  # noqa: E402
from adapters.oanda import (OandaAdapter, OandaV2Adapter, OandaV3Adapter, OandaV4Adapter,  # noqa: E402
                            PATrendTracerAdapter, PATrendTracerV2Adapter, PATrendTracerV3Adapter,
                            OrbBotAdapter, SupertrendAdapter, MdsSupertrendAdapter, OrbBotV2Adapter,
                            SuperTrendV2Adapter)
from adapters import base                                                          # noqa: E402

FIELDS = ['row_type', 'date', 'time_et', 'wta_symbol', 'instrument', 'direction', 'trade_id',
          'box', 'grade', 'planned_entry', 'actual_fill', 'stop_loss', 'tp1', 'tp2', 'tp3',
          'box_w_pips', 'x', 'rr', 'units', 'risk_usd', 'spread_pips', 'adx', 'banner',
          'exit_time_et', 'exit_price', 'exit_reason', 'pnl_usd', 'pnl_r', 'mfe_r',
          'trail_armed', 'financing', 'rule_tag', 'dry_run', 'notes']

LOG = """2026-10-28 09:00:00,001 - INFO - 📝 Logging to: X (a new file each day)
2026-10-28 09:00:00,002 - WARNING - 🕒 ANY-TIME MODE — session hours OFF
2026-10-28 09:00:00,003 - INFO - WTA-BOT OANDA — PRACTICE — ['EURUSD', 'GBPUSD'] on M5 | sizing pip
2026-10-28 09:00:01,000 - INFO -    Trading 2 symbols: EURUSD, GBPUSD
2026-10-28 09:05:03,000 - INFO - ⏭️  EURUSD: [R-11] stop 4.0 pips < 10 ticks
2026-10-28 09:05:04,000 - INFO - ⏭️  GBPUSD: [R27] R27-REJECT: 12 min since the triggering close (logged for resolution)
2026-10-28 09:05:05,000 - INFO - ⏭️  GBPUSD: DRY RUN — would LONG 10000 GBP_USD
2026-10-28 09:10:00,000 - ERROR - ❌ OANDA GET x -> HTTP 503
2026-10-28 09:15:00,000 - INFO - 💓 alive Wed 09:15 ET | TRADING ANY TIME | open trades 1
2026-10-28 09:16:00,000 - INFO -
🔔 R-61 flatten 16:15 ET: closing 0 bot trade(s)
"""


def row(**kw):
    return {k: kw.get(k, '') for k in FIELDS}


class OandaAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        rows = [
            row(row_type='TRADE', date='2026-10-28', time_et='09:30', wta_symbol='EURUSD', trade_id='1',
                direction='LONG', grade='A', x='+0.120', rr='2.10', spread_pips='0.8', risk_usd='20.00',
                exit_time_et='10:00', exit_reason='take profit', pnl_usd='40.00', pnl_r='2.00',
                mfe_r='2.30', trail_armed='yes', notes='slip 0.3p vs quote; box as drawn: ...'),
            row(row_type='TRADE', date='2026-10-28', time_et='11:00', wta_symbol='GBPUSD', trade_id='2',
                direction='SHORT', grade='B', x='-0.050', rr='1.90', spread_pips='1.2', risk_usd='20.00',
                exit_time_et='11:20', exit_reason='stop loss', pnl_usd='-20.00', pnl_r='-1.00',
                mfe_r='0.10', trail_armed='no', notes='slip 0.1p vs quote'),
            row(row_type='TRADE', date='2026-10-28', time_et='12:00', wta_symbol='EURUSD', trade_id='3',
                direction='LONG', grade='A', notes='slip 0.0p vs quote'),                       # open
            row(row_type='TRADE', date='2026-10-28', time_et='12:05', wta_symbol='GBPUSD', grade='C',
                dry_run='yes', exit_reason='DRY-RUN (not sent)'),
            row(row_type='NOTE', date='2026-10-28', time_et='09:05', wta_symbol='GBPUSD',
                rule_tag='R27-REJECT', notes='12 min since the triggering close; passed every other gate'),
        ]
        with open(os.path.join(d, 'WTA-OANDA_trade_log_261028.csv'), 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
        open(os.path.join(d, 'WTA-OANDA_trade_log_261028.csv.bak'), 'w').write('junk')
        with open(os.path.join(d, 'WTA-Bot-OANDA-2026-10-28.log'), 'w', encoding='utf-8') as fh:
            fh.write(LOG)
        with open(os.path.join(d, 'active_trades_oanda.json'), 'w') as fh:
            json.dump({'3': {'wta_symbol': 'EURUSD', 'direction': 'LONG', 'units': 10000, 'entry': 1.1}}, fh)
        with open(os.path.join(d, 'WTA-Bot-OANDA.cfg'), 'w') as fh:
            fh.write("[OANDA]\nEnvironment = practice\nAccessToken = SECRET\nHeartbeatMinutes = 15\n"
                     "[Safety]\nDryRun = false\n[Session]\nRestrictToSessionHours = true ; R-58\n")
        self.a = OandaAdapter(d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_trades_and_kpis(self):
        t = self.a.trades()
        self.assertEqual([x.status for x in t], ['closed', 'closed', 'open', 'dry_run'])
        self.assertEqual(t[0].slippage_pips, 0.3)
        k = metrics.kpis(t)
        self.assertEqual((k['closed'], k['open'], k['dry_run'], k['wins']), (2, 1, 1, 1))
        self.assertEqual(k['win_rate'], 0.5)
        self.assertEqual(k['expectancy_r'], 0.5)
        self.assertEqual(k['pnl_usd'], 20.0)
        self.assertEqual(k['profit_factor'], 2.0)
        self.assertEqual(metrics.daily_pnl(t)[-1]['cumulative_usd'], 20.0)
        self.assertEqual({g['grade']: g['expectancy_r'] for g in metrics.by_grade(t)}, {'A': 2.0, 'B': -1.0})
        self.assertEqual(metrics.mfe_vs_r(t)['avg_give_back_r'], 0.7)
        self.assertEqual(metrics.execution(t)['orders'], 3)

    def test_rejections_no_double_count(self):
        r = metrics.rejections(self.a.rejections())
        self.assertEqual({x['rule']: x['count'] for x in r['by_rule']}, {'R-11': 1, 'R27-REJECT': 1})

    def test_health(self):
        h = self.a.health()
        self.assertEqual(h.session_mode, 'any time')          # CLI --anytime beats the cfg
        self.assertFalse(h.dry_run)
        self.assertEqual(h.symbols, ['EURUSD', 'GBPUSD'])
        self.assertTrue(h.heartbeat_text.startswith('💓 alive'))
        self.assertNotIn('R-61', h.heartbeat_text)             # next record is not folded in
        self.assertEqual(h.last_log_line.strftime('%H:%M'), '09:16')
        self.assertIn('HTTP 503', h.last_error)
        self.assertEqual(len(h.open_trades), 1)
        self.assertNotIn('SECRET', json.dumps(h.to_dict(), default=str))

    def test_empty_folder(self):
        with tempfile.TemporaryDirectory() as d:
            a = OandaAdapter(d)
            s = metrics.summary(a.trades(), a.rejections(), a.signals())
            self.assertEqual(s['kpis']['closed'], 0)
            self.assertIsNone(s['kpis']['win_rate'])
            self.assertEqual(s['signals']['total'], 0)
            self.assertIsNone(s['signals']['take_rate'])
            json.dumps(a.health().to_dict())

    def test_signals(self):
        def box(t, inst, d, key, sl, e, t1, t2, t3):
            return (f"2026-10-28 {t},000 - INFO - 📦 {inst}: new {d} box {key} | Current Reading is Neutral | "
                    f"Stop Loss: {sl} ($6.70) | Entry: {e} | Take Profit 1: {t1} ($6.70) | "
                    f"Take Profit 2: {t2} ($13.40) | Take Profit 3: {t3} ($1,020.10)\n")
        log = (LOG.splitlines(True)[2]
               + box('09:01:00', 'EUR_USD', 'LONG', '2026-10-28 08:55', '1.1000', '1.1010', '1.1020', '1.1030', '1.1040')
               + box('09:01:01', 'GBP_USD', 'SHORT', '2026-10-28 08:55', '1.3100', '1.3090', '1.3080', '1.3070', '1.3060')
               + box('09:01:02', 'USD_JPY', 'LONG', '2026-10-28 08:50', '157.000', '157.100', '157.200', '157.300', '157.400')
               + "2026-10-28 09:01:03,000 - INFO - ⏭️  EURUSD: [R-10] R/R 0.8 < 1.8\n"
               "2026-10-28 09:01:04,000 - INFO - ⏭️  GBPUSD: [R-11] stop 1.3x spread < 5x\n"
               "2026-10-28 09:02:04,000 - INFO - ⏭️  GBPUSD: [R-11] stop 1.2x spread < 5x\n"
               "2026-10-28 09:05:00,000 - INFO - ✅ EURUSD: LONG 10000 EUR_USD @ 1.1009 (trade 7), SL 1.1, grade A\n"
               "2026-10-28 09:20:00,000 - INFO - ⏭️  EURUSD: [R-15] box spent — own TP1 hit\n"
               "2026-10-28 09:30:00,000 - INFO - 📝 Logging to: X (a new file each day)\n"
               "2026-10-28 09:30:00,001 - INFO - WTA-BOT OANDA — PRACTICE — ['EURUSD'] on M1 | sizing pip\n"
               + box('09:30:01', 'EUR_USD', 'LONG', '2026-10-28 08:55', '1.1000', '1.1010', '1.1020', '1.1030', '1.1040')
               + "2026-10-28 09:30:02,000 - INFO - ✅ EURUSD: LONG 10000 EUR_USD @ 1.1011 (trade 9), SL 1.1, grade A\n"
               + box('09:40:00', 'EUR_USD', 'SHORT', '2026-10-28 09:39', '1.1050', '1.1040', '1.1030', '1.1020', '1.1010')
               + "2026-10-28 09:40:01,000 - INFO - ⏭️  EURUSD: DRY RUN — would SHORT 10000 EUR_USD\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'WTA-Bot-OANDA-2026-10-28.log'), 'w', encoding='utf-8') as fh:
                fh.write(log)
            sig = OandaAdapter(d).signals()
        by = {(s.symbol, s.direction): s for s in sig}
        self.assertEqual(len(sig), 4)                             # the re-logged box is not a new signal
        eu = by[('EURUSD', 'LONG')]
        self.assertEqual((eu.outcome, eu.trade_id), ('traded', '7, 9'))   # R-15 after the exit doesn't undo it
        self.assertEqual((eu.stop, eu.entry, eu.tp3, eu.stop_usd, eu.tp3_usd), (1.1, 1.101, 1.104, 6.7, 1020.1))
        self.assertEqual((eu.reading, eu.timeframe, eu.bar_time), ('Neutral', 'M5', '2026-10-28 08:55'))
        gb = by[('GBPUSD', 'SHORT')]
        self.assertEqual((gb.outcome, gb.rule, gb.skips), ('rejected', 'R-11', 2))
        self.assertEqual(by[('USDJPY', 'LONG')].outcome, 'waiting')
        es = by[('EURUSD', 'SHORT')]
        self.assertEqual((es.outcome, es.timeframe), ('dry_run', 'M1'))
        m = metrics.signals(sig)
        self.assertEqual(m['outcomes'], {'traded': 1, 'rejected': 1, 'waiting': 1, 'dry_run': 1})
        self.assertEqual(m['take_rate'], 0.5)
        self.assertEqual(m['recent'][0]['time'], '09:40:00')      # newest first


class OandaV2AdapterTest(unittest.TestCase):
    def test_v1_and_v2_read_only_their_own_files(self):
        v2_log = ("2026-10-28 09:00:00,001 - INFO - 📝 Logging to: X (a new file each day)\n"
                  "2026-10-28 09:00:00,003 - INFO - WTA-BOT OANDA v2 — PRACTICE — ['EURUSD'] on H4 | account x\n"
                  "2026-10-28 09:01:00,000 - INFO - 📦 EUR_USD: new LONG box 2026-10-28 04:00 | Current Reading is "
                  "Neutral | Stop Loss: 1.1000 ($60.00) | Entry: 1.1060 | Take Profit 1: 1.1120 ($60.00) | "
                  "Take Profit 2: 1.1180 ($120.00) | Take Profit 3: 1.1240 ($180.00)\n"
                  "2026-10-28 09:01:01,000 - INFO - ⏭️  EURUSD: [CONFIRM] waiting for a close above the arrow bar's high 1.1072\n"
                  "2026-10-28 09:15:00,000 - INFO - 💓 alive Wed 09:15 ET | TRADING ANY TIME | open trades 0\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'WTA-Bot-OANDAv2-2026-10-28.log'), 'w', encoding='utf-8') as fh:
                fh.write(v2_log)
            with open(os.path.join(d, 'WTA-Bot-OANDA-2026-10-28.log'), 'w', encoding='utf-8') as fh:
                fh.write(LOG)
            with open(os.path.join(d, 'WTA-OANDAv2_trade_log_261028.csv'), 'w', newline='', encoding='utf-8') as fh:
                w = csv.DictWriter(fh, fieldnames=FIELDS)
                w.writeheader()
                w.writerow(row(row_type='TRADE', date='2026-10-28', time_et='09:30', wta_symbol='EURUSD',
                               trade_id='9', direction='LONG', exit_time_et='12:00', pnl_usd='60.00', pnl_r='1.00'))
            with open(os.path.join(d, 'WTA-Bot-OANDA.cfg'), 'w') as fh:
                fh.write("[OANDA]\nEnvironment = practice\nAccessToken = SECRET\n[Session]\nRestrictToSessionHours = true\n")
            with open(os.path.join(d, 'WTA-Bot-OANDAv2.cfg'), 'w') as fh:
                fh.write("[OANDA]\nAccountId = x-007\n[Session]\nRestrictToSessionHours = false\n")
            a1, a2 = OandaAdapter(d), OandaV2Adapter(d)
            self.assertEqual([os.path.basename(p) for p in a1.log_files()], ['WTA-Bot-OANDA-2026-10-28.log'])
            self.assertEqual([os.path.basename(p) for p in a2.log_files()], ['WTA-Bot-OANDAv2-2026-10-28.log'])
            self.assertEqual(a1.trades(), [])
            self.assertEqual([t.trade_id for t in a2.trades()], ['9'])
            self.assertEqual(a2._cfg()['session_hours'], False)        # v2 cfg overlays v1's
            h = a2.health()
            self.assertEqual((h.timeframe, h.session_mode), ('H4', 'any time'))
            s = a2.signals()
            self.assertEqual((len(s), s[0].outcome, s[0].rule, s[0].timeframe), (1, 'rejected', 'CONFIRM', 'H4'))
            self.assertEqual({r.rule for r in a2.rejections()}, {'CONFIRM'})
            self.assertNotIn('SECRET', json.dumps(h.to_dict(), default=str))

    def test_pa_trend_tracer_reads_only_its_own_files(self):
        pa_log = ("2026-10-28 02:21:04,079 - INFO - 📝 Logging to: X (a new file each day)\n"
                  "2026-10-28 02:21:04,109 - WARNING - 🕒 ANY-TIME MODE — session hours OFF: entries whenever OANDA reports\n"
                  "2026-10-28 02:21:04,110 - INFO - PATRENDTRACER — PRACTICE — ['EURUSD', 'GBPUSD'] on M5 (trend H1 EMA200, "
                  "pullback EMA20/50) | account x-008 | ANY TIME, no flatten\n"
                  "2026-10-28 02:21:04,483 - INFO - 💓 alive Wed 02:21 ET | TRADING ANY TIME (session hours off) | open trades 0\n"
                  "2026-10-28 02:21:05,000 - INFO - 📦 EUR_USD: new SHORT box 2026-10-28 01:00 | Current Reading is Strong Down | "
                  "Stop Loss: 1.11231 ($2.20) | Entry: 1.11209 | Take Profit 1: 1.11187 ($2.20) | "
                  "Take Profit 2: 1.11165 ($4.40) | Take Profit 3: 1.11143 ($6.60)\n"
                  "2026-10-28 02:21:06,000 - INFO - ⏭️  EURUSD: [TRIGGER] waiting for a break below the setup bar's low 1.11209\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'PATrendTracer-2026-10-28.log'), 'w', encoding='utf-8') as fh:
                fh.write(pa_log)
            with open(os.path.join(d, 'WTA-Bot-OANDA-2026-10-28.log'), 'w', encoding='utf-8') as fh:
                fh.write(LOG)
            with open(os.path.join(d, 'PATrendTracer.cfg'), 'w') as fh:
                fh.write("[OANDA]\nAccountId = x-008\n[Trading]\nSymbolsToTrade = EURUSD,GBPUSD\n")
            a1, pa = OandaAdapter(d), PATrendTracerAdapter(d)
            self.assertEqual([os.path.basename(p) for p in pa.log_files()], ['PATrendTracer-2026-10-28.log'])
            self.assertEqual([os.path.basename(p) for p in a1.log_files()], ['WTA-Bot-OANDA-2026-10-28.log'])
            h = pa.health()
            self.assertEqual((h.timeframe, h.session_mode, h.symbols), ('M5', 'any time', ['EURUSD', 'GBPUSD']))
            self.assertTrue(h.heartbeat_text.startswith('💓 alive'))
            s = pa.signals()
            self.assertEqual((len(s), s[0].direction, s[0].entry, s[0].rule), (1, 'SHORT', 1.11209, 'TRIGGER'))
            self.assertEqual(pa.trades(), [])                        # no trade log yet: zero trades, no error

    def test_orb_bot_reads_only_its_own_files(self):
        orb_log = ("2026-10-28 23:09:46,651 - INFO - 📝 Logging to: X (a new file each day)\n"
                   "2026-10-28 23:09:46,670 - WARNING - 🕒 ANY-TIME MODE — no forced flatten.\n"
                   "2026-10-28 23:09:46,670 - INFO - ORB_BOT — PRACTICE — ['EURUSD', 'GBPUSD'] on M5 | LDN 03:00 ET +15m, "
                   "last entry 07:30, NY 09:30 ET +15m, last entry 14:00 | account x-009 | no flatten\n"
                   "2026-10-28 23:09:47,006 - INFO - 💓 alive Wed 23:09 ET | TRADING ANY TIME (session hours off) | open trades 0\n"
                   "2026-10-28 23:09:50,511 - INFO - 📦 EUR_USD: new LONG box NY 2026-10-28 12:55 ET | Current Reading is Neutral | "
                   "Stop Loss: 1.11448 ($3.42) | Entry: 1.11482 | Take Profit 1: 1.11516 ($3.42) | "
                   "Take Profit 2: 1.11550 ($6.83) | Take Profit 3: 1.11584 ($10.25)\n"
                   "2026-10-28 23:09:52,398 - INFO - ⏭️  EURUSD: [R-15] box spent — own SL hit (+1 more)\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'ORB_Bot-2026-10-28.log'), 'w', encoding='utf-8') as fh:
                fh.write(orb_log)
            with open(os.path.join(d, 'WTA-Bot-OANDA-2026-10-28.log'), 'w', encoding='utf-8') as fh:
                fh.write(LOG)
            with open(os.path.join(d, 'ORB_Bot.cfg'), 'w') as fh:
                fh.write("[OANDA]\nAccountId = x-009\n[Trading]\nSymbolsToTrade = EURUSD,GBPUSD\n")
            a1, orb = OandaAdapter(d), OrbBotAdapter(d)
            self.assertEqual([os.path.basename(p) for p in orb.log_files()], ['ORB_Bot-2026-10-28.log'])
            self.assertEqual([os.path.basename(p) for p in a1.log_files()], ['WTA-Bot-OANDA-2026-10-28.log'])
            h = orb.health()
            self.assertEqual((h.timeframe, h.session_mode, h.symbols), ('M5', 'any time', ['EURUSD', 'GBPUSD']))
            s = orb.signals()
            self.assertEqual((len(s), s[0].direction, s[0].bar_time, s[0].entry, s[0].outcome, s[0].rule),
                             (1, 'LONG', 'NY 2026-10-28 12:55 ET', 1.11482, 'rejected', 'R-15'))
            self.assertEqual(orb.trades(), [])

    def test_each_variant_reads_only_its_own_log(self):
        with tempfile.TemporaryDirectory() as d:
            names = {OandaV3Adapter: 'WTA-Bot-OANDAv3-2026-11-02.log', OandaV4Adapter: 'WTA-Bot-OANDAv4-2026-11-02.log',
                     PATrendTracerV2Adapter: 'PATrendTracerv2-2026-11-02.log',
                     PATrendTracerV3Adapter: 'PATrendTracerv3-2026-11-02.log',
                     SupertrendAdapter: 'Supertrend-2026-11-02.log',
                     MdsSupertrendAdapter: 'MDS-Supertrend-2026-11-02.log',
                     SuperTrendV2Adapter: 'SuperTrendv2-2026-11-02.log',
                     OrbBotAdapter: 'ORB_Bot-2026-11-02.log', OrbBotV2Adapter: 'ORB_Botv2-2026-11-02.log',
                     OandaAdapter: 'WTA-Bot-OANDA-2026-11-02.log', PATrendTracerAdapter: 'PATrendTracer-2026-11-02.log'}
            for name in names.values():
                open(os.path.join(d, name), 'w').close()
            for cls, name in names.items():
                self.assertEqual([os.path.basename(p) for p in cls(d).log_files()], [name])

    def test_supertrend_signals_are_webhooks(self):
        log = ("2026-11-02 00:52:28,254 - INFO - 📝 Logging to: X (a new file each day)\n"
               "2026-11-02 00:52:28,369 - INFO - SUPERTREND — PRACTICE — ['EURUSD', 'GBPUSD', 'USDJPY'] on H1 | account x-014\n"
               "2026-11-02 00:52:28,690 - INFO - 💓 alive Mon 00:52 ET | waiting for H1 webhooks | SIGNALS ONLY | open trades 0\n"
               "2026-11-02 01:00:01,000 - INFO - 📡 EURUSD: SHORT signal, bar DRYRUN-TEST2, alert price 1.1\n"
               "2026-11-02 01:00:02,000 - INFO - ⏭️  EURUSD: DRY RUN — would SHORT 10000 EUR_USD (~1.11819), SIGNALS ONLY\n"
               "2026-11-02 02:00:01,000 - INFO - 📡 GBPUSD: LONG signal, bar 2026-11-02 01:00, alert price 1.34\n"
               "2026-11-02 02:00:02,000 - INFO - ✅ GBPUSD: LONG 10000 GBP_USD @ 1.34005 (trade 7), SIGNALS ONLY\n"
               "2026-11-02 03:00:01,000 - INFO - 📡 USDJPY: LONG signal, bar 2026-11-02 02:00, alert price None\n"
               "2026-11-02 03:00:02,000 - INFO - ⏭️  USDJPY: already LONG — staying in trade 3\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'Supertrend-2026-11-02.log'), 'w', encoding='utf-8') as fh:
                fh.write(log)
            st = SupertrendAdapter(d)
            s = st.signals()
            self.assertEqual([x.outcome for x in s], ['dry_run', 'traded', 'rejected'])
            self.assertEqual((s[0].direction, s[0].entry, s[0].timeframe), ('SHORT', 1.1, 'H1'))
            self.assertEqual((s[1].trade_id, s[2].rule, s[2].entry), ('7', 'ALREADY', None))
            self.assertEqual(st.health().session_mode, 'webhook')

    def test_account_reads_own_account_and_never_returns_the_token(self):
        from adapters import oanda
        calls = []

        class R:
            status_code = 200
            def json(self):
                return {'account': {'balance': '100012.50', 'NAV': '100020.00', 'unrealizedPL': '7.50',
                                    'currency': 'USD', 'openTradeCount': 2}}
        real = oanda.requests.get
        try:
            oanda.requests.get = lambda url, **kw: calls.append((url, kw)) or R()
            oanda._account_cache.clear()
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, 'WTA-Bot-OANDA.cfg'), 'w') as fh:
                    fh.write("[OANDA]\nEnvironment = practice\nAccessToken = SECRET-TOKEN\nAccountId = x-001\n")
                with open(os.path.join(d, 'ORB_Botv2.cfg'), 'w') as fh:
                    fh.write("[OANDA]\nAccountId = x-016\n")
                a = OrbBotV2Adapter(d).account()
                self.assertEqual((a['balance'], a['nav'], a['unrealized_pl'], a['open_trade_count']),
                                 (100012.5, 100020.0, 7.5, 2))
                self.assertNotIn('SECRET-TOKEN', json.dumps(a))
                url, kw = calls[0]
                self.assertEqual(url, 'https://api-fxpractice.oanda.com/v3/accounts/x-016/summary')
                self.assertEqual(kw['headers']['Authorization'], 'Bearer SECRET-TOKEN')
                OrbBotV2Adapter(d).account()                         # cached: no second call
                self.assertEqual(len(calls), 1)
                with open(os.path.join(d, 'ORB_Botv2.cfg'), 'w') as fh:
                    fh.write("[OANDA]\n")                            # never falls back to v1's account
                oanda._account_cache.clear()
                self.assertIn('no AccountId', OrbBotV2Adapter(d).account()['error'])
        finally:
            oanda.requests.get = real
            oanda._account_cache.clear()

    def test_process_check_matches_the_whole_file_name(self):
        class P:
            info = {'name': 'python.exe'}
            def cmdline(self):
                return ['python', r'C:\Projects\AI-Trading\WTA-Oanda\MDS-Supertrend.py']
        real = base.psutil
        try:
            base.psutil = type('psutil', (), {'process_iter': staticmethod(lambda attrs: [P()]),
                                              'NoSuchProcess': Exception, 'AccessDenied': Exception})
            self.assertTrue(base.process_running('MDS-Supertrend.py'))
            self.assertFalse(base.process_running('Supertrend.py'))
        finally:
            base.psutil = real

    def test_trade_chart_reads_only_open_trades_and_never_returns_the_token(self):
        import json
        from adapters import oanda
        calls = []

        class R:
            status_code = 200
            def json(self):
                return {'candles': [{'time': '2026-11-10T15:00:00.000000000Z', 'complete': True,
                                     'mid': {'o': '1.1', 'h': '1.2', 'l': '1.0', 'c': '1.15'}}]}
        real = oanda.requests.get
        try:
            oanda.requests.get = lambda url, **kw: calls.append((url, kw)) or R()
            oanda._candle_cache.clear()
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, 'WTA-Bot-OANDA.cfg'), 'w') as fh:
                    fh.write("[OANDA]\nAccessToken = SECRET-TOKEN\nEnvironment = practice\n[Signals]\nGranularity = M5\n")
                with open(os.path.join(d, 'active_trades_oanda.json'), 'w') as fh:
                    json.dump({'7': {'instrument': 'EUR_USD', 'wta_symbol': 'EURUSD', 'direction': 'LONG',
                                     'entry': 1.1, 'stop_loss': 1.05, 'tp1': 1.2, 'granularity': 'H1',
                                     'opened_at': '2026-11-10 09:00:00'}}, fh)
                a = OandaAdapter(d)
                r = a.trade_chart('7')
                self.assertNotIn('SECRET-TOKEN', json.dumps(r))
                self.assertEqual((r['instrument'], r['granularity'], r['levels']),
                                 ('EUR_USD', 'H1', {'entry': 1.1, 'stop_loss': 1.05, 'tp1': 1.2}))
                self.assertEqual(r['candles'][0]['t'], '2026-11-10 10:00:00')     # 15:00 UTC = 10:00 AM EST
                self.assertTrue(calls[0][0].endswith('/v3/instruments/EUR_USD/candles'))
                self.assertEqual(calls[0][1]['params']['granularity'], 'H1')
                a.trade_chart('7')
                self.assertEqual(len(calls), 1)                                   # cached
                self.assertIn('error', a.trade_chart('8'))                        # not an open trade
                self.assertEqual(len(calls), 1)
        finally:
            oanda.requests.get = real

    def test_trade_chart_shows_live_trailing_stop_from_own_account(self):
        import json
        from adapters import oanda
        calls = []

        class R:
            status_code = 200
            def __init__(self, url):
                self.url = url
            def json(self):
                if '/trades/' in self.url:     # trail armed, hard stop cancelled by the trail
                    return {'trade': {'state': 'OPEN', 'unrealizedPL': '12.50',
                                      'takeProfitOrder': {'price': '1.3'},
                                      'trailingStopLossOrder': {'trailingStopValue': '1.12', 'distance': '0.002'}}}
                return {'candles': [{'time': '2026-11-10T15:00:00.000000000Z', 'complete': True,
                                     'mid': {'o': '1.1', 'h': '1.2', 'l': '1.0', 'c': '1.15'}}]}
        real = oanda.requests.get
        try:
            oanda.requests.get = lambda url, **kw: calls.append(url) or R(url)
            oanda._candle_cache.clear()
            oanda._trade_cache.clear()
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, 'WTA-Bot-OANDA.cfg'), 'w') as fh:
                    fh.write("[OANDA]\nAccessToken = SECRET-TOKEN\nAccountId = x-001\n")
                with open(os.path.join(d, 'WTA-Bot-OANDAv3.cfg'), 'w') as fh:
                    fh.write("[OANDA]\nAccountId = x-012\n")
                with open(os.path.join(d, 'active_trades_oanda_v3.json'), 'w') as fh:
                    json.dump({'7': {'instrument': 'EUR_USD', 'direction': 'LONG', 'entry': 1.1,
                                     'stop_loss': 1.05, 'tp1': 1.2, 'granularity': 'H1', 'trailing_armed': True,
                                     'opened_at': '2026-11-10 09:00:00'}}, fh)
                r = OandaV3Adapter(d).trade_chart('7')
                self.assertNotIn('SECRET-TOKEN', json.dumps(r))
                self.assertTrue(any(u.endswith('/v3/accounts/x-012/trades/7') for u in calls))   # its own account
                self.assertEqual((r['live']['trailing_stop'], r['live']['trail_distance'], r['live']['take_profit']),
                                 (1.12, 0.002, 1.3))
                self.assertNotIn('stop_loss', r['levels'])          # the cancelled hard stop is not drawn
                self.assertEqual(r['levels']['tp1'], 1.2)
        finally:
            oanda.requests.get = real


if __name__ == '__main__':
    unittest.main()
