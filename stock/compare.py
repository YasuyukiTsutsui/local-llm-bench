"""「価格だけ」と「ニュースあり」を、同じ日・同じ市場の組で比べる。 python stock/compare.py

3市場は同じ日に一緒に動くので、日ごとにまとめて入れ替え、差が偶然で出る確率を調べる。
"""
from collections import defaultdict

import numpy as np

from backtest import DIR, days_of, lines, load, sha
from market import MARKETS

px, pools = load()
prob = {}
for r in lines(DIR / "pred.jsonl"):
    if r["prob_up"] is not None and r["prompt_sha"] == sha(r["market"], r["day"], r["arm"], px, pools):
        prob[r["market"], r["day"], r["arm"]] = r["prob_up"]
rows = []
for mk, m in MARKETS.items():
    rs = px[m["symbol"]]
    at = {r["date"]: i for i, r in enumerate(rs)}
    for d in days_of(mk, px, "2026-04-01", "2026-12-18"):
        if (mk, d, "price") in prob and (mk, d, "news") in prob:
            i = at[d]
            ret = (rs[i + 1]["open"] + rs[i + 1]["div"]) / rs[i]["open"] - 1
            rows.append((mk, d, prob[mk, d, "price"], prob[mk, d, "news"], ret))
rng = np.random.default_rng(0)


def block(name, rs):
    d = np.array([r[1] for r in rs])
    p, n, ret = (np.array([r[k] for r in rs], float) for k in (2, 3, 4))
    up = ret > 0
    hp, hn = (p >= .5) == up, (n >= .5) == up
    bp, bn = (p - up) ** 2, (n - up) ** 2
    days = np.unique(d, return_inverse=True)[1]
    k = days.max() + 1
    dh, db = np.bincount(days, hn.astype(float) - hp), np.bincount(days, bn - bp)
    flip = rng.choice([-1, 1], (10000, k))
    ph, pb = (np.mean(np.abs(flip @ x) >= abs(x.sum()) - 1e-12) for x in (dh, db))
    base = max(up.mean(), 1 - up.mean())
    sure = np.abs(n - .5) >= .08
    r = lambda x: np.corrcoef(x, ret)[0, 1]
    print(f"{name:6}{len(rs)}件 的中 価格{hp.mean():.1%} ニュース{hn.mean():.1%} 常に買い{up.mean():.1%} (差が偶然の確率 {ph:.2f}) / Brier 価格{bp.mean():.4f} ニュース{bn.mean():.4f} (同 {pb:.2f})"
          f" / 確率と値動きの相関 価格{r(p):+.2f} ニュース{r(n):+.2f} / 自信のある日(50%から8以上離れた){sure.sum()}件 {(hn[sure].mean() if sure.any() else float('nan')):.1%} / 答えが分かれた {np.mean((p >= .5) != (n >= .5)):.0%}")


for mk in MARKETS:
    block(mk, [r for r in rows if r[0] == mk])
block("合計", rows)
for a, b, t in (("2026-04", "2026-06z", "4〜6月"), ("2026-07", "2026-09z", "7〜9月"), ("2026-10", "2026-12z", "10〜12月")):
    block(t, [r for r in rows if a <= r[1] <= b])
