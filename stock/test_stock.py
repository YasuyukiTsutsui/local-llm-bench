"""python -m unittest discover -s stock"""
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger  # noqa: E402
from market import parse, unsplit  # noqa: E402
from predict import already, recent, valid  # noqa: E402
from score import score  # noqa: E402

R = lambda d, o, div=0.0: dict(date=d, open=o, close=o, div=div)
ROWS = [R("2026-05-07", 100), R("2026-05-08", 110), R("2026-05-11", 99), R("2026-05-12", 108.9)]   # +10%, -10%, +10%
P = lambda t, p: dict(made_at=t, prob_up=p)


class Score(unittest.TestCase):
    def test_cost_and_hold(self):
        r = score("1489", [P("2026-05-06T23:00:00+00:00", .6), P("2026-05-07T23:00:00+00:00", .4), P("2026-05-10T23:00:00+00:00", .7)], ROWS, .01)
        self.assertAlmostEqual(r["net_return"], .99 * 1.1 * .99 * .99 * 1.1 - 1)   # 買い、売り、買い
        self.assertAlmostEqual(r["hold_return"], .99 * 1.1 * .9 * 1.1 - 1)
        self.assertEqual((r["hit_rate"], r["trades"], r["scored"]), (1, 3, 3))
        self.assertAlmostEqual(r["brier"], (.16 + .16 + .09) / 3)
        self.assertIn("早い", r["verdict"])

    def test_after_open_moves_to_next_day(self):
        # 始値(9:00)ちょうど以降の記録は、その日の予測に使わない
        r = score("1489", [P("2026-05-07T00:00:00+00:00", .9)], ROWS, 0)
        self.assertEqual((r["scored"], r["days"]), (1, 2))
        self.assertEqual(r["hit_rate"], 0)

    def test_missing_day_keeps_position(self):
        r = score("1489", [P("2026-05-06T23:00:00+00:00", .6)], ROWS, 0)
        self.assertEqual((r["scored"], r["missing"], r["trades"]), (1, 2, 1))
        self.assertAlmostEqual(r["net_return"], r["hold_return"])

    def test_latest_before_open_and_future(self):
        r = score("1489", [P("2026-05-06T22:00:00+00:00", .1), P("2026-05-06T23:59:59+00:00", .9), P("2026-05-12T01:00:00+00:00", .9)], ROWS, 0)
        self.assertEqual((r["scored"], r["hit_rate"], r["recorded"]), (1, 1, 3))
        self.assertEqual(score("1489", [P("2026-05-12T01:00:00+00:00", .9)], ROWS, 0)["scored"], 0)
        self.assertEqual(score("1489", [P("2026-05-11T01:00:00+00:00", .9)], ROWS, 0)["scored"], 0)   # 翌日の始値がまだない

    def test_dividend(self):
        rows = [R("2026-05-07", 100), R("2026-05-08", 98, 3)]
        r = score("1489", [P("2026-05-06T23:00:00+00:00", .6)], rows, 0)
        self.assertAlmostEqual(r["net_return"], .01)

    def test_us_daylight_saving(self):
        rows = [R("2026-07-01", 100), R("2026-07-02", 101)]   # 夏は 13:30 UTC に始まる
        self.assertEqual(score("SP500", [P("2026-07-01T13:29:00+00:00", .6)], rows, 0)["scored"], 1)
        self.assertEqual(score("SP500", [P("2026-07-01T13:30:00+00:00", .6)], rows, 0)["scored"], 0)

    def test_pass_needs_both(self):
        def run(daily, flat_last):
            rows, v = [], 100.0
            from datetime import date, timedelta
            for i in range(12):
                rows.append(R((date(2026, 5, 7) + timedelta(i)).isoformat(), v)); v *= 1 + daily
            return score("1489", [P("2026-05-06T23:00:00+00:00", .4 if flat_last else .6)], rows, .001, min_days=10)["verdict"]
        self.assertEqual(run(.01, False), "不合格")   # 持ち続けたのと同じでは勝ちではない
        self.assertEqual(run(-.01, True), "不合格")   # 指数には勝っても 10% に届かない


class Ledger(unittest.TestCase):
    def test_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.jsonl"
            ledger.append({"prob_up": .6}, p); ledger.append({"prob_up": .7}, p)
            self.assertEqual(len(ledger.load(p)), 2)
            lines = p.read_text(encoding="utf-8").splitlines()
            r = json.loads(lines[0]); r["prob_up"] = .1
            p.write_text("\n".join([json.dumps(r), lines[1]]) + "\n", encoding="utf-8")
            self.assertRaises(ValueError, ledger.load, p)
            p.write_text(lines[1] + "\n", encoding="utf-8")   # 1行目を消した場合
            self.assertRaises(ValueError, ledger.load, p)


class Valid(unittest.TestCase):
    def test_valid(self):
        ok = {"prob_up": .5, "rationale": "x", "evidence": ["N1"]}
        self.assertTrue(valid(ok, {"N1"}))
        for bad in ({**ok, "prob_up": 55}, {**ok, "prob_up": True}, {**ok, "evidence": ["N9"]}, {**ok, "rationale": ""}, None, []):
            self.assertFalse(valid(bad, {"N1"}))


class Prices(unittest.TestCase):
    OPEN = 1797811200   # 2026-12-21 09:00(日本時間)

    def chart(self, at, close=None):
        return {"meta": {"gmtoffset": 32400, "regularMarketPrice": 3469.0, "regularMarketTime": at,
                         "currentTradingPeriod": {"regular": {"start": self.OPEN + 86400, "end": self.OPEN + 86400 + 23400}}},
                "timestamp": [self.OPEN - 259200, self.OPEN],
                "indicators": {"quote": [{"open": [3400.0, 3420.0], "close": [3415.0, close]}]}}

    def test_fill_after_close(self):
        self.assertEqual(parse(self.chart(self.OPEN + 23400))[-1]["close"], 3469.0)

    def test_keep_none(self):
        self.assertIsNone(parse(self.chart(self.OPEN + 23399))[-1]["close"])   # まだ取引中
        self.assertIsNone(parse(self.chart(self.OPEN + 86400 + 23400))[-1]["close"])   # 現在値が別の日のもの

    def test_keep_value(self):
        self.assertEqual(parse(self.chart(self.OPEN + 23400, 3460.0))[-1]["close"], 3460.0)


class Unsplit(unittest.TestCase):
    def test_only_broken_days(self):
        rows = [dict(open=o, close=o) for o in (380.0, 37.0, 37.5, 383.0)]
        unsplit(rows, [10.0])
        self.assertEqual([r["open"] for r in rows], [380.0, 370.0, 375.0, 383.0])
        rows = [dict(open=o, close=o) for o in (380.0, 300.0, 310.0)]   # ただの急落は直さない
        unsplit(rows, [10.0])
        self.assertEqual(rows[1]["open"], 300.0)


class Already(unittest.TestCase):
    def test_once_per_day(self):
        rows = [R("2026-12-21", 1), R("2026-12-22", 1)]
        t = lambda s: datetime.fromisoformat(s + "+00:00")
        led = [dict(market="1489", made_at="2026-12-22T02:00:00+00:00")]
        self.assertTrue(already("1489", rows, t("2026-12-22T09:00:00"), led))
        self.assertFalse(already("TOPIX", rows, t("2026-12-22T09:00:00"), led))
        self.assertFalse(already("1489", rows + [R("2026-12-23", 1)], t("2026-12-23T01:00:00"), led))   # 次の取引日が始まった


class Recent(unittest.TestCase):
    def test_last_ten(self):
        rows = [R(f"2026-05-{d:02}", 1000 + d) for d in range(1, 16)] + [dict(date="2026-05-16", open=1, close=None, div=0)]
        got = recent(rows).split("、")
        self.assertEqual((len(got), got[0], got[-1]), (10, "05-06 1,006.0", "05-15 1,015.0"))


if __name__ == "__main__":
    unittest.main()
