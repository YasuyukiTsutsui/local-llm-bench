"""HTML レポートに入れる数字をまとめて、results/stock-report-20261222/data.json に書く。"""
import json
from datetime import date

import numpy as np

import tone
from backtest import DIR, lines, load, sha, wilson
from config import Config
from market import MARKETS
from words import DATA
from words_priced import CUT, HIKE, panel
from words_run import BOJ, FOMC, GROUPS

W, OUT = DATA / "words", DATA.parents[1] / "results" / "stock-report-20261222"
J = lambda f: json.loads(f.read_text(encoding="utf-8"))
px, pools = load()
cost = Config().raw["stock"]["cost_one_way"]
rec = [r for r in lines(DIR / "pred.jsonl") if r["prompt_sha"] == sha(r["market"], r["day"], r["arm"], px, pools)]
D = {"hits": [], "equity": {}, "hist": {}}
for mk, m in MARKETS.items():
    rows = px[m["symbol"]]
    at = {r["date"]: i for i, r in enumerate(rows)}
    D["equity"][mk] = {}
    for arm in ("price", "news"):
        q = sorted((r["day"], r["prob_up"]) for r in rec if r["market"] == mk and r["arm"] == arm)
        ret = [(rows[at[d] + 1]["open"] + rows[at[d] + 1]["div"]) / rows[at[d]]["open"] - 1 for d, _ in q]
        k = sum((p >= .5) == (x > 0) for (_, p), x in zip(q, ret))
        lo, hi = wilson(k, len(q))
        D["hits"].append(dict(market=mk, arm=arm, n=len(q), hit=k / len(q), lo=lo, hi=hi, up=sum(x > 0 for x in ret) / len(ret)))
        eq, hold, pos, a, b = 1.0, 1 - cost, 0, [], []
        for (d, p), x in zip(q, ret):
            w = int(p >= .5)
            if w != pos:
                eq, pos = eq * (1 - cost), w
            eq *= 1 + x * pos
            hold *= 1 + x
            a.append(round(eq - 1, 4)); b.append(round(hold - 1, 4))
        D["equity"][mk] |= {"days": [d for d, _ in q], arm: a, "hold": b}
for arm in ("price", "news"):
    v = np.array([r["prob_up"] for r in rec if r["arm"] == arm])
    D["hist"][arm] = [[x, int(((v >= x / 100 - .01) & (v < x / 100 + .01)).sum())] for x in range(36, 68, 2)]
    D["hist"][arm + "_n"] = [len(v), int((np.abs(v - .5) >= .08).sum())]

# 織り込み: 発表前日を0とした1年国債の利回り(bp)
D["priced"] = {}
for lang, days, name in (("ja", BOJ, "日銀"), ("en", FOMC, "FOMC")):
    ds, y, p = panel(lang)
    at = {d: i for i, d in enumerate(ds)}
    g = {"hike": [], "hold": []}
    for d in days:
        i = at.get(d)
        if i is None or i < 20 or d in CUT[lang]:
            continue
        g["hike" if d in HIKE[lang] else "hold"].append(dict(d=d, v=[None if i + k >= len(y) else round((y[i + k] - y[i - 1]) * 100, 2) for k in range(-20, 6)]))
    D["priced"][name] = {k: dict(each=v, mean=[round(float(np.mean([e["v"][j] for e in v if e["v"][j] is not None])), 2) for j in range(26)]) for k, v in g.items()}
    if lang == "ja":   # 利回りが大きく上がった/下がった日の翌日の、銀行と指数の差
        bank, top = ({r["date"]: r for r in x} for x in (J(W / "sectors.json")["ja"]["銀行"], px["1306.T"]))
        dy, q = np.r_[np.nan, np.diff(y) * 100], []
        for k in range(1, len(ds) - 2):
            if all(ds[k + j] in bank and bank[ds[k + j]]["close"] for j in range(3)):
                f = lambda t: (t[ds[k + 1]]["open"] / t[ds[k]]["close"] - 1, t[ds[k + 2]]["open"] / t[ds[k + 1]]["open"] - 1)
                b, t = f(bank), f(top)
                q.append((dy[k], b[0] - t[0], b[1] - t[1]))
        q = np.array(q)
        lo, hi = np.quantile(q[:, 0], [.2, .8])
        D["bank"] = {n: dict(n=int(s.sum()), night=round(float(q[s, 1].mean() * 100), 3), day=round(float(q[s, 2].mean() * 100), 3),
                             night_se=round(float(q[s, 1].std() / s.sum() ** .5 * 100), 3), day_se=round(float(q[s, 2].std() / s.sum() ** .5 * 100), 3))
                     for n, s in (("up", q[:, 0] >= hi), ("down", q[:, 0] <= lo))}

per = J(W / "periods.json")
grp = {n: g for g, ns in GROUPS.items() for n in ns}
D["themes"] = {mk: [dict(name=n, group=grp[n.replace("(専用)", "")], count=t["count"], r=[t[k]["r"] for k in ("前", "同日", "後1日", "後5日")], sig=[t[k]["p_all"] < .05 for k in ("前", "同日", "後1日", "後5日")],
                         same=[per[mk][x]["themes"][n]["同日"]["r"] for x in ("2025前半", "2025後半", "2026前半", "2026後半")]) for n, t in per[mk]["全期間"]["themes"].items()] for mk in MARKETS}
D["groups"] = list(GROUPS)
D["cand"] = [dict(m=c["market"], n=c["name"].replace("語:", ""), k=c["key"], x=c["r"], y=c["r2"]) for c in J(W / "confirm.json")["candidates"]]
sec = J(W / "sectors-result.json")
D["candSec"] = [dict(m={"ja": "日本", "en": "米国"}[c["country"]] + "・" + c["sector"], n=c["name"], k=c["key"], x=c["r"], y=c["r2"]) for c in sec["candidates"]]
pick = ["利上げ", "利下げ(専用)", "利下げ", "金利上昇", "賃上げ・給与(専用)", "雇用削減・失業(専用)", "景気後退(専用)", "関税・貿易(専用)", "原油高", "円安", "AI・半導体", "懸念・警戒", "期待・好感", "急落・暴落"]
D["sector"] = {lang: dict(words=[w for w in pick if w in next(r for s, r in sec["full"].items() if s[:2] == lang)["themes"]],
                          rows=[dict(name=s[3:], r={w: [r["themes"][w]["同日"]["r"], r["themes"][w]["同日"]["p_all"] < .05] for w in pick if w in r["themes"]}) for s, r in sec["full"].items() if s[:2] == lang]) for lang in ("ja", "en")}
news, tp = tone.load()
D["tone"] = tone.result(news, tp)
D["weekly"] = {mk: tone.weekly(news, tp, mk) for mk in ("TOPIX", "SP500")}
rd = DATA / "read"
gold, llm, tt = J(rd / "gold.json"), J(rd / "sample-b20-low.json"), {x["id"]: x["title"] for x in J(rd / "sample.json")}
D["read"] = [dict(t=tt[k], kind=g["kind"], dir=g["dir"], lk=llm[k]["kind"], ld=llm[k]["dir"]) for k, g in gold.items()]
D["made"] = date.today().isoformat()
(OUT / "data.json").write_text(json.dumps(D, ensure_ascii=False, default=lambda o: o.item()), encoding="utf-8")
print({k: len(json.dumps(v, ensure_ascii=False, default=str)) for k, v in D.items()})
print(D["bank"], D["hist"], [(k, len(v["hike"]["each"]), len(v["hold"]["each"]), v["hike"]["mean"], v["hold"]["mean"]) for k, v in D["priced"].items()], {k: (len(v), v[0]["d"]) for k, v in D["weekly"].items()}, D["tone"]["TOPIX"], sep="\n")
page = (DATA.parent / "report_page.html").read_text(encoding="utf-8")
(OUT / "index.html").write_text(page.replace("/*DATA*/", (OUT / "data.json").read_text(encoding="utf-8").replace("</", "<\\/")), encoding="utf-8")
