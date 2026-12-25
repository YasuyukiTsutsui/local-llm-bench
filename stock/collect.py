"""過去の検証の段階1: 株価と過去の見出しを集めて保存する。予測はしない。続きから再開できる。

  python stock/collect.py [--start 2026-04-01] [--end 2026-12-21]
保存先は stock/data/backtest/。段階2(backtest.py)はここだけを読み、ネットにはつながない。
Google ニュースの過去の記事は、時刻が一律の値に置き換わっていて、日付しか信用できない。日付だけを保存する。
"""
import argparse
import json
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

from market import CONTEXT, MARKETS, get, prices

OUT = Path(__file__).resolve().parent / "data" / "backtest"


def fetch(query, lang, a, b):
    loc = "hl=ja&gl=JP&ceid=JP:ja" if lang == "ja" else "hl=en-US&gl=US&ceid=US:en"
    root = ET.fromstring(get(f"https://news.google.com/rss/search?q={urllib.parse.quote(f'{query} after:{a} before:{b}')}&{loc}"))
    return [{"date": parsedate_to_datetime(i.findtext("pubDate")).date().isoformat(), "title": re.sub(r"\s+", " ", i.findtext("title"))[:160],
             "source": i.findtext("source")} for i in root.iter("item")]


def collect(mk, start, end, lock, log):
    m, day = MARKETS[mk], start
    f = OUT / f"news-{mk}.jsonl"
    done = {json.loads(l)["from"] for l in f.read_text(encoding="utf-8").splitlines()} if f.exists() else set()
    while day <= end:
        a, b = day.isoformat(), (day + timedelta(1)).isoformat()
        if a not in done:
            items = [i for i in fetch(m["news"], m["lang"], a, b) if a <= i["date"] <= b]
            with lock, f.open("a", encoding="utf-8") as h:
                h.write(json.dumps({"from": a, "to": b, "items": items}, ensure_ascii=False) + "\n")
            time.sleep(1.5)
        day += timedelta(2)
    log(f"{mk}: 終わり")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", type=date.fromisoformat, default=date(2026, 4, 1))
    p.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 21))
    a = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "prices.json"
    if not f.exists():
        f.write_text(json.dumps({s: prices(s, "2y") for s in {*(m["symbol"] for m in MARKETS.values()), *CONTEXT.values()}}), encoding="utf-8")
    lock, ts = threading.Lock(), []
    for mk in MARKETS:
        ts.append(threading.Thread(target=collect, args=(mk, a.start - timedelta(4), a.end, lock, lambda t: print(t, flush=True))))
        ts[-1].start()
    for t in ts:
        t.join()


if __name__ == "__main__":
    main()
