"""過去の検証に未来の情報が混ざらないこと。python stock/test_backtest.py"""
import copy
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest as B  # noqa: E402
from market import CONTEXT, MARKETS, open_time  # noqa: E402

DAYS = [(date(2026, 1, 5) + timedelta(n)).isoformat() for n in range(200) if (date(2026, 1, 5) + timedelta(n)).weekday() < 5]
SYM = {*(m["symbol"] for m in MARKETS.values()), *CONTEXT.values()}
PX = {s: [dict(date=d, open=100 + n % 7, close=101 + n % 5, div=0.0) for n, d in enumerate(DAYS)] for s in SYM}
POOL = [{"date": (date(2026, 1, 1) + timedelta(n // 4)).isoformat(), "title": f"記事{n}", "source": "x"} for n in range(900)]


class NoLeak(unittest.TestCase):
    def test_future_does_not_change_question(self):
        for mk in MARKETS:
            for d in DAYS[100:140:7]:
                want, _ = B.question(mk, d, "news", PX, POOL)
                px, pool = copy.deepcopy(PX), copy.deepcopy(POOL)
                for rows in px.values():
                    for r in rows:
                        if r["date"] >= d:   # 当日の始値も答えの一部なので、変えても影響してはいけない
                            r.update(open=9e9, close=9e9, div=9e9)
                edge = (date.fromisoformat(d) - timedelta(B.LAG[mk])).isoformat()
                for i in pool:
                    if i["date"] > edge:
                        i["title"] = "未来の記事"
                self.assertEqual(B.question(mk, d, "news", px, pool)[0], want)

    def test_past_does_change_question(self):
        px = copy.deepcopy(PX)
        px["1489.T"][99]["close"] = 12345
        self.assertNotEqual(B.question("1489", DAYS[100], "price", px, POOL)[0], B.question("1489", DAYS[100], "price", PX, POOL)[0])

    def test_news_day_ends_before_open(self):
        # 見出しの日付が太平洋時間でも、その日の終わりは始値より前
        for mk in MARKETS:
            for d in DAYS:
                for off in (-7, -8):
                    last = date.fromisoformat(d) - timedelta(B.LAG[mk])
                    end = datetime.combine(last + timedelta(1), datetime.min.time(), timezone(timedelta(hours=off)))
                    self.assertLessEqual(end, open_time(mk, d))

    def test_price_arm_has_no_news(self):
        self.assertIn("(取得できず)", B.question("1489", DAYS[100], "price", PX, POOL)[0])

    def test_last_day_without_answer_is_skipped(self):
        self.assertNotIn(DAYS[-1], B.days_of("1489", PX, DAYS[0], DAYS[-1]))


if __name__ == "__main__":
    unittest.main()
