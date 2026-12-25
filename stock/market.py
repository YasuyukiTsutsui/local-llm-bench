"""株価とニュースの見出しを取る。どちらも無料の公開情報。"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

# TOPIX は指数そのものが取れないので、連動する ETF(1306)で代用する。S&P 500 は配当を含まない指数の値
MARKETS = {
    "1489": dict(symbol="1489.T", name="1489(日経平均高配当株50指数に連動するETF)", tz="Asia/Tokyo", open=(9, 0), news="日経平均 OR 高配当株", lang="ja"),
    "TOPIX": dict(symbol="1306.T", name="TOPIX(連動するETF 1306で代用)", tz="Asia/Tokyo", open=(9, 0), news="TOPIX OR 東証 OR 日銀", lang="ja"),
    "SP500": dict(symbol="^GSPC", name="S&P 500", tz="America/New_York", open=(9, 30), news='"S&P 500" OR "Federal Reserve"', lang="en"),
}
CONTEXT = {"日経平均": "^N225", "S&P 500": "^GSPC", "VIX": "^VIX", "ドル円": "JPY=X"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for wait in (5, 20, None):   # 混雑の断りは、間をあけて2回までやり直す
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if wait is None or e.code not in (429, 502, 503):
                raise
            time.sleep(wait)


def prices(symbol, days="6mo"):
    """古い順の [{date, open, close, div}]。始値のない日は除く。終値が未確定なら close は None。"""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range={days}&interval=1d&events=div%2Csplit"
    return parse(json.loads(get(url))["chart"]["result"][0])


def parse(r):
    """chart の result を prices() の形にする。"""
    off = timezone(timedelta(seconds=r["meta"]["gmtoffset"]))
    day = lambda t: datetime.fromtimestamp(t, off).date().isoformat()
    div = {}
    for d in (r.get("events") or {}).get("dividends", {}).values():
        div[day(d["date"])] = div.get(day(d["date"]), 0) + d["amount"]
    q = r["indicators"]["quote"][0]
    rows = {day(t): dict(date=day(t), open=o, close=c, div=div.get(day(t), 0.0))
            for t, o, c in zip(r["timestamp"], q["open"], q["close"]) if o}
    out = [rows[k] for k in sorted(rows)]
    unsplit(out, [s["numerator"] / s["denominator"] for s in (r.get("events") or {}).get("splits", {}).values()])
    if out and out[-1]["close"] is None:
        out[-1]["close"] = last_close(r["meta"], r["timestamp"], out[-1]["date"], day)
    return out


def unsplit(rows, ratios):
    """分割の前後で、一部の日だけ調整もれの値が返ることがある(1306 の 2026-03-30 と 31 が10分の1)。前の日と桁をそろえる。"""
    prev = None
    for r in rows:
        for k in [x for q in ratios for x in (q, 1 / q)]:
            if prev and abs(r["open"] / prev - 1) > .4 and abs(r["open"] * k / prev - 1) < .2:
                r.update(open=r["open"] * k, close=r["close"] and r["close"] * k)
                break
        prev = r["close"] or r["open"]


def last_close(meta, stamps, date, day):
    """Yahoo は終わった直近の日本市場でも close を返さないことがある。取引が終わっていると分かるときだけ現在値で埋める。"""
    at, span = meta.get("regularMarketTime"), (meta.get("currentTradingPeriod") or {}).get("regular")
    if not at or not span or day(at) != date:
        return None
    start = next(t for t in stamps if day(t) == date)   # 行の時刻は取引の開始
    return meta.get("regularMarketPrice") if at >= start + span["end"] - span["start"] else None


def news(query, lang, now, hours=30, limit=25):
    """now より前に出た見出しだけを、新しい順に返す。"""
    loc = "hl=ja&gl=JP&ceid=JP:ja" if lang == "ja" else "hl=en-US&gl=US&ceid=US:en"
    root = ET.fromstring(get(f"https://news.google.com/rss/search?q={urllib.parse.quote(query + ' when:2d')}&{loc}"))
    out = []
    for i in root.iter("item"):
        at = parsedate_to_datetime(i.findtext("pubDate"))
        if now - timedelta(hours=hours) <= at <= now:
            out.append((at, re.sub(r"\s+", " ", i.findtext("title"))[:160]))
    out.sort(reverse=True)
    return [{"id": f"N{n}", "at": at.isoformat(), "title": t} for n, (at, t) in enumerate(out[:limit], 1)]


def open_time(market, date):
    m = MARKETS[market]
    y, mo, d = map(int, date.split("-"))
    return datetime(y, mo, d, *m["open"], tzinfo=ZoneInfo(m["tz"]))
