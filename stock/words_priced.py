"""織り込みの分析: 日銀と FOMC の会合ごとに、市場の利上げ予想(1年国債の利回り)が何日前から動いたかと、株の反応を並べる。

  python stock/words_priced.py          # 表
  python stock/words_priced.py heads    # 会合の前に出ていた「確率・織り込み」の見出し
利回りは財務省と米財務省の公式データ。D0 は発表日。日本の会合は昼ごろ、FOMC は米国の取引時間中に発表され、どちらもその日の終値に入る。
"""
import csv
import json
import re
import sys
from datetime import date, datetime, timedelta

import numpy as np

from words import DATA, surprise, titles
from words_run import BOJ, FOMC

W = DATA / "words"
HIKE = {"ja": {"2025-01-24", "2025-12-19", "2026-06-16", "2026-09-18", "2026-12-18"}, "en": {"2026-09-16", "2026-12-09"}}
CUT = {"ja": set(), "en": {"2025-09-17", "2025-10-29", "2025-12-10"}}
STEPS = [-60, -40, -20, -10, -5, -1, 0, 1, 5]


def yields():
    ja, en = {}, {}
    for f in ("jgb_all.csv", "jgb_now.csv"):
        for r in csv.reader((W / "rates" / f).read_text(encoding="cp932").splitlines()):
            m = re.match(r"R(\d+)\.(\d+)\.(\d+)$", r[0]) if r else None
            if m and r[1] != "-":
                ja[date(2018 + int(m[1]), int(m[2]), int(m[3])).isoformat()] = (float(r[1]), float(r[2]))
    for y in (2025, 2026):
        for r in csv.DictReader((W / "rates" / f"us_{y}.csv").read_text().splitlines()):
            en[datetime.strptime(r["Date"], "%m/%d/%Y").date().isoformat()] = (float(r["1 Yr"]), float(r["2 Yr"]))
    return {"ja": ja, "en": en}


def panel(lang):
    """その国の取引日でそろえた終値の表。{名前: 配列}"""
    px, sec = json.loads((DATA / "backtest" / "prices.json").read_text(encoding="utf-8")), json.loads((W / "sectors.json").read_text(encoding="utf-8"))
    y = yields()[lang]
    base = px["1306.T" if lang == "ja" else "^GSPC"]
    ds = [r["date"] for r in base if r["date"] in y]
    def col(rows):   # 配当を足し戻した値
        c, k, out = {}, 1.0, {}
        prev = None
        for r in rows:
            if r["close"]:
                if prev:
                    k *= (r["close"] + r["div"]) / prev
                prev, out[r["date"]] = r["close"], k
        return np.array([out.get(d, np.nan) for d in ds])
    p = {"指数": col(base)}
    if lang == "ja":
        p |= {"1489": col(px["1489.T"]), "ドル円": col(px["JPY=X"])}
    p |= {n: col(r) for n, r in sec[lang].items()}
    return ds, np.array([y[d][0] for d in ds]), p


def ret(v, i, a, b):
    if i + a < 0 or i + b >= len(v):
        return np.nan
    return v[i + b] / v[i + a] - 1


def corr(a, b):
    ok = ~np.isnan(a) & ~np.isnan(b)
    a, b = a[ok], b[ok]
    r = float(np.corrcoef(a, b)[0, 1])
    null = [abs(np.corrcoef(np.roll(a, s), b)[0, 1]) for s in range(20, len(a) - 20)]
    return r, (1 + sum(x >= abs(r) for x in null)) / (1 + len(null)), len(a)


def main():
    news = titles()
    for lang, days, who in (("ja", BOJ, "日銀"), ("en", FOMC, "FOMC")):
        ds, y, p = panel(lang)
        bank = "銀行" if lang == "ja" else "金融"
        p["銀行−指数"] = p[bank] / p["指数"]
        at = {d: i for i, d in enumerate(ds)}
        print(f"\n■ {who} 1年国債の利回りの動き(ベーシスポイント。0.25%の利上げ=25)")
        rec = {}
        for d in days:
            i = at.get(d)
            if i is None:
                print(d, "その日の利回りなし")
                continue
            kind = "利上げ" if d in HIKE[lang] else "利下げ" if d in CUT[lang] else "据え置き"
            seg = [(y[i + b] - y[i + a]) * 100 if i + a >= 0 and i + b < len(y) else np.nan for a, b in zip(STEPS, STEPS[1:])]
            rec[d] = (i, kind, seg)
            print(f"  {d} {kind:5}" + " ".join(f"{a}→{b}:{v:+5.1f}" for (a, b), v in zip(zip(STEPS, STEPS[1:]), seg))
                  + f" | 指数 前20日{ret(p['指数'], i, -20, -1):+.1%} 当日{ret(p['指数'], i, -1, 0):+.1%} 後5日{ret(p['指数'], i, 0, 5):+.1%}"
                  + f" | 銀行−指数 前20日{ret(p['銀行−指数'], i, -20, -1):+.1%} 当日{ret(p['銀行−指数'], i, -1, 0):+.1%} 後5日{ret(p['銀行−指数'], i, 0, 5):+.1%}"
                  + (f" | ドル円 前20日{ret(p['ドル円'], i, -20, -1):+.1%} 当日{ret(p['ドル円'], i, -1, 0):+.1%}" if lang == "ja" else ""))
        for kind in ("利上げ", "利下げ", "据え置き"):
            v = np.array([s for _, k, s in rec.values() if k == kind])
            if len(v):
                print(f"  平均 {kind} {len(v)}回: " + " ".join(f"{a}→{b}:{x:+.1f}" for (a, b), x in zip(zip(STEPS, STEPS[1:]), np.nanmean(v, 0))))
        i0 = [i for i, _, _ in rec.values()]
        dy = np.r_[np.nan, np.diff(y) * 100]
        print(f"  発表日の利回りの動き(予想とのずれ)の大きさ {np.mean(np.abs(dy[i0])):.1f}bp、ほかの日 {np.nanmean(np.abs(np.delete(dy, i0))):.1f}bp")
        print("  ずれと、発表当日の株の動き(会合だけ):", " ".join(f"{n} {np.corrcoef(dy[i0], [ret(p[n], i, -1, 0) for i in i0])[0, 1]:+.2f}" for n in ("指数", "銀行−指数", *(["1489", "ドル円"] if lang == "ja" else ["半導体", "公益"]))), f"({len(i0)}回)")
        r1 = {n: np.r_[np.nan, v[1:] / v[:-1] - 1] for n, v in p.items()}
        out = []
        for n, r in r1.items():
            (a, pa, n1), (b, pb, _) = corr(dy, r), corr(dy[:-1], r[1:])
            out.append((a, f"{n} 同日{a:+.2f}{'*' if pa < .01 else ''} 翌日{b:+.2f}{'*' if pb < .01 else ''}"))
        print(f"  全日({n1}日)の利回りの動きとの相関(* は p<0.01): " + " / ".join(t for _, t in sorted(out, reverse=True)))
        pat = re.compile(r"利上げ" if lang == "ja" else r"\bhikes?\b|rais\w+ rates", re.I)
        raw = np.full(len(ds), np.nan)
        for k in range(1, len(ds)):
            ts = [t for n in range((date.fromisoformat(ds[k]) - date.fromisoformat(ds[k - 1])).days) for t in news[lang].get((date.fromisoformat(ds[k]) - timedelta(n)).isoformat(), ())]
            raw[k] = np.mean([bool(pat.search(t)) for t in ts]) if len(ts) >= 8 else np.nan
        x = surprise(raw)
        win = lambda a, b: np.array([(y[i + b] - y[i + a]) if i + a >= 0 and i + b < len(y) else np.nan for i in range(len(y))])
        print("  「利上げ」の見出しが増えた日と、利回りの動き: " + " / ".join("{} {:+.2f}(p={:.2f})".format(t, *corr(x, win(a, b))[:2]) for t, a, b in
              (("20〜6日前", -20, -6), ("5〜2日前", -6, -2), ("前日", -2, -1), ("当日", -1, 0), ("翌日", 0, 1), ("2〜5日後", 1, 5))))


def heads():
    news = titles()
    for f in sorted(W.glob("priced-*.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            for i in json.loads(l)["items"]:
                news[f.stem[7:9]][i["date"]].add(i["title"])
    pat = {"ja": re.compile(r"(?=.*利上げ)(?=.*(織り込|確率|観測))(?=.*(\d+ ?[%％割]|割|完全|ほぼ))"), "en": re.compile(r"(?=.*(hike|cut|rate))(?=.*(odds|priced|pricing|probability|chance|bets))(?=.*\d)", re.I)}
    for lang, days in (("ja", BOJ), ("en", FOMC)):
        for d in days:
            lo = (date.fromisoformat(d) - timedelta(60)).isoformat()
            lo = max([lo] + [x for x in days if x < d][-1:])   # 前の会合より後だけ
            x = [(k, t) for k in sorted(news[lang]) if lo < k < d for t in sorted(news[lang][k]) if pat[lang].search(t)]
            print(f"\n{d} {len(x)}件")
            for k, t in x[::max(1, len(x) // 7)][:8]:
                print("  ", (date.fromisoformat(k) - date.fromisoformat(d)).days, "日", t[:95])


if __name__ == "__main__":
    heads() if sys.argv[1:] == ["heads"] else main()
