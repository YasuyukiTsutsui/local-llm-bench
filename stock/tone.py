"""良い見出しと悪い見出しの差(辞書による試算)。 python stock/tone.py"""
import json
import re
from datetime import date

import numpy as np

from backtest import DIR
from market import MARKETS
from words import KEYS, series, surprise, targets, test, titles

W = {"ja": dict(pos="上昇|反発|続伸|高値|期待|好感|回復|改善|増益|上方修正|楽観|急騰|堅調|プラス", neg="下落|反落|続落|安値|懸念|警戒|悪化|減益|下方修正|悲観|急落|暴落|軟調|マイナス|不安|重荷|後退",
                rep="終値|大引|前引|後場|前場|寄り付|午前|午後|一時|反発|反落|続伸|続落|速報"),
     "en": dict(pos=r"\b(?:gains?|rall\w+|rises?|jumps?|surges?|record|highs?|optimism|hopes?|beats?|strong|climbs?|rebounds?|soars?)\b",
                neg=r"\b(?:falls?|drops?|sinks?|plunge\w*|tumbles?|sell-?off|fears?|worr\w+|concerns?|weak\w*|losses|slides?|slips?|worst|recession)\b", rep=r"\b(?:close[sd]?|ends?|ended|opens?|today|live|wrap|futures)\b")}


def flags(lang, t, rx):
    p, n, r = (bool(rx[k].search(t)) for k in ("pos", "neg", "rep"))
    return [p, n, p and not r, n and not r]


def load():
    return titles(), json.loads((DIR / "prices.json").read_text(encoding="utf-8"))


def result(news, px):
    out = {}
    for mk, m in MARKETS.items():
        rx = {k: re.compile(v, re.I) for k, v in W[m["lang"]].items()}
        ns = news[m["lang"]]
        rows = [r for r in px[m["symbol"]] if r["date"] >= min(ns)]
        two = []
        for x in series(mk, ns, rows, {d: np.array([flags(m["lang"], t, rx) for t in ts], float) for d, ts in ns.items()}):
            bal = lambda i: (x[:, i] - x[:, i + 1]) / (x[:, i] + x[:, i + 1] + .02)
            two.append(np.column_stack([surprise(bal(0)), surprise(bal(2))]))
        t = targets(rows)
        out[mk] = {}
        for k in KEYS:
            r, p, _, half, *_ = test(two[0] if k in ("前", "同日") else two[1], t[k])
            out[mk][k] = [dict(r=round(float(r[i]), 3), p=round(float(p[i]), 3), first=round(float(half[0][i]), 3), second=round(float(half[1][i]), 3)) for i in (0, 1)]
    return out


def weekly(news, px, mk):
    """週ごとの、良い見出しと悪い見出しの割合と、その週の値動き。"""
    m = MARKETS[mk]
    rx = {k: re.compile(v, re.I) for k, v in W[m["lang"]].items()}
    wk = lambda d: date.fromisoformat(d).isocalendar()[:2]
    c, rows, out = {}, [r for r in px[m["symbol"]] if r["close"]], []
    for d, ts in news[m["lang"]].items():
        e = c.setdefault(wk(d), [d, 0, 0, 0])
        e[0] = min(e[0], d)
        for t in ts:
            p, n, *_ = flags(m["lang"], t, rx)
            e[1] += p; e[2] += n; e[3] += 1
    last = {}
    for r in rows:
        last[wk(r["date"])] = r["close"]
    ks = sorted(last)
    ret = {b: last[b] / last[a] - 1 for a, b in zip(ks, ks[1:])}
    for k in sorted(c):
        d, p, n, t = c[k]
        if t >= 20 and k in ret:
            out.append(dict(d=d, pos=round(p / t, 4), neg=round(n / t, 4), n=t, ret=round(ret[k], 4)))
    return out


if __name__ == "__main__":
    for mk, r in result(*load()).items():
        for i, n in enumerate(("全部", "値動きの報告を除く")):
            print(mk, n, " ".join(f"{k} {v[i]['r']:+.2f}(p={v[i]['p']:.2f})" for k, v in r.items()))
