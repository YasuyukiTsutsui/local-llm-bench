"""織り込みが大きく進んだ日(1年国債の利回りが動いた日)に、どんな話題の見出しが多かったか。 python stock/words_drivers.py"""
import re
from datetime import date, timedelta

import numpy as np

from words import surprise, titles
from words_priced import corr, panel
from words_run import BOJ, FOMC

TOPIC = {"ja": {"日銀幹部の発言・会見": r"総裁|副総裁|審議委員|委員.{0,8}(氏|主張|発言)|講演|会見|主な意見|タカ派", "物価の統計": r"CPI|消費者物価|企業物価|物価上昇|卸売物価", "賃上げ": r"賃上げ|賃金|春闘", "短観・景気": r"短観|GDP|景気",
                "中東・原油": r"中東|イラン|ホルムズ|原油", "関税": r"関税", "財政・政局": r"財政|国債|選挙|首相|政権", "米国の金利・FRB": r"FRB|FOMC|米金利|米利上げ|米利下げ|米CPI|米雇用", "株の急落": r"急落|暴落|大幅安|ショック"},
         "en": {"FRB幹部の発言": r"powell|warsh|fed (?:chair|official|governor|president)|speech|jackson hole|minutes|says", "物価の統計": r"cpi|pce|ppi|inflation (?:data|report)|inflation", "雇用の統計": r"jobs?|payrolls?|unemployment|labor", "中東・原油": r"iran|oil|war|hormuz",
                "関税": r"tariffs?", "景気": r"gdp|retail sales|recession|economy", "政治": r"trump|election|congress|shutdown", "株の急落": r"plunge\w*|sell-?off|tumbles?|sinks?|worst"}}

news = titles()
for lang, meet in (("ja", BOJ), ("en", FOMC)):
    ds, y, p = panel(lang)
    dy = np.r_[np.nan, np.diff(y) * 100]
    def day(k):
        n = (date.fromisoformat(ds[k]) - date.fromisoformat(ds[k - 1])).days
        return [t for j in range(n) for t in sorted(news[lang].get((date.fromisoformat(ds[k]) - timedelta(j)).isoformat(), ()))]
    ts = [[] if k == 0 else day(k) for k in range(len(ds))]
    print(f"\n■ {lang} 利回りの動きの大きさと、話題の増え方の相関(* は p<0.01)")
    out = []
    for n, pat in TOPIC[lang].items():
        rx = re.compile(pat if lang == "ja" else rf"\b(?:{pat})\b", 0 if lang == "ja" else re.I)
        x = surprise(np.array([np.mean([bool(rx.search(t)) for t in q]) if len(q) >= 8 else np.nan for q in ts]))
        (a, pa, _), (b, pb, _) = corr(x, np.abs(dy)), corr(x, dy)
        out.append((a, f"{n}: 大きさ{a:+.2f}{'*' if pa < .01 else ''} 向き{b:+.2f}{'*' if pb < .01 else ''}"))
    print("  " + " / ".join(t for _, t in sorted(out, reverse=True)))
    key = re.compile(r"日銀|利上げ|金利|物価|CPI|植田" if lang == "ja" else r"\bfed\b|rate|inflation|jobs|yield", 0 if lang == "ja" else re.I)
    order = [k for k in np.argsort(-np.abs(np.nan_to_num(dy))) if ts[k]][:12]
    for k in sorted(order):
        x = [t for t in ts[k] if key.search(t)][:3]
        near = min((abs((date.fromisoformat(m) - date.fromisoformat(ds[k])).days), m) for m in meet)
        print(f"  {ds[k]} {dy[k]:+.1f}bp (会合まで/から{near[0]}日) " + " ‖ ".join(t[:58] for t in x))
    if lang == "ja":
        import json
        from words import DATA
        sec = json.loads((DATA / "words" / "sectors.json").read_text(encoding="utf-8"))["ja"]["銀行"]
        top = {r["date"]: r for r in json.loads((DATA / "backtest" / "prices.json").read_text(encoding="utf-8"))["1306.T"]}
        bank = {r["date"]: r for r in sec}
        f = lambda t, k, c1, c2, j: t[ds[k + 1]][c1] / t[ds[k + j]][c2] - 1
        ok = [k for k in range(1, len(ds) - 2) if all(ds[k + j] in bank and bank[ds[k + j]]["close"] for j in range(3))]
        gap, rest = np.full(len(ds), np.nan), np.full(len(ds), np.nan)
        for k in ok:
            r = lambda t: (t[ds[k + 1]]["open"] / t[ds[k]]["close"] - 1, t[ds[k + 2]]["open"] / t[ds[k + 1]]["open"] - 1)
            (g1, r1), (g2, r2) = r(bank), r(top)
            gap[k], rest[k] = g1 - g2, r1 - r2
        h = len(ds) // 2
        print("  利回り上昇 → 翌日の銀行−指数: 前日終値→翌日始値 {:+.2f}(p={:.3f})、翌日始値→次の始値 {:+.2f}(p={:.3f})".format(*corr(dy, gap)[:2], *corr(dy, rest)[:2]),
              "前半 {:+.2f} 後半 {:+.2f}".format(corr(dy[:h], rest[:h])[0], corr(dy[h:], rest[h:])[0]))
