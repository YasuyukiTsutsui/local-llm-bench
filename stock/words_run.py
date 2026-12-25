"""docs/word-analysis-plan.md のとおりに、探す → 候補を固定 → 1回だけ確かめる。

  python stock/words_run.py discover   # 2026-04〜12。候補を stock/data/words/candidates.json に書く
  python stock/words_run.py confirm    # 2025-01〜2026-03。候補だけを試す
  python stock/words_run.py sectors    # 業種ごと。探す → 確かめるを続けて行う
  python stock/words_run.py periods    # 国・話題のまとまり・時期ごとの表
  python stock/words_run.py events     # 日銀・FOMC の発表日の値動き
"""
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta

import numpy as np

from backtest import DIR
from market import MARKETS
from words import DATA, KEYS, THEMES, analyse, rank, targets, titles, topic_counts

SEEK, CHECK = ("2026-04-01", "2026-12-31"), ("2025-01-01", "2026-03-31")
AFTER = ["後1日", "後5日", "揺れ"]
CAND = DATA / "words" / "candidates.json"
# 公式の日程(FRB と日銀のページで確認)。結果の発表日
FOMC = "2025-01-29 2025-03-19 2025-05-07 2025-06-18 2025-07-30 2025-09-17 2025-10-29 2025-12-10 2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09".split()
BOJ = "2025-01-24 2025-03-19 2025-05-01 2025-06-17 2025-07-31 2025-09-19 2025-10-30 2025-12-19 2026-01-23 2026-03-19 2026-04-28 2026-06-16 2026-07-31 2026-09-18 2026-10-30 2026-12-18".split()


def tokens(news, lang, limit=150):
    """機械的に選ぶ単語。探す期間の見出しの0.7%以上に出るもの。数字だけ、媒体名、値動きの円は除く。"""
    pat = re.compile(r"[一-龥々]{2,6}|[ァ-ヴー]{3,}|\b[A-Z]{2,5}\b") if lang == "ja" else re.compile(r"\b[a-z][a-z'-]{3,}\b")
    c, n = Counter(), 0
    for d, ts in news.items():
        if d >= SEEK[0]:
            n += len(ts)
            for t in ts:
                c.update(set(pat.findall(t if lang == "ja" else t.lower())))
    drop = re.compile(r"円(安|高|台|超|割|押|突破)|銭|万円|^日(続|寄|前|大|掲|発)|ロイター|通信|ニュース|株探|フィスコ|アドバイザー|伊藤|ブルームバーグ")
    words = [w for w, k in c.most_common() if k >= n * .007 and not drop.search(w)][:limit]
    return {"語:" + w: (re.escape(w) if lang == "ja" else re.escape(w)) for w in words}


def load():
    return titles(), json.loads((DIR / "prices.json").read_text(encoding="utf-8")), *topic_counts()


def table(r):
    print(f"\n{r['market']} {r['from']}〜{r['to']} 使えた日数 " + " ".join(f"{k}{r['n_' + k]}" for k in KEYS))
    for name, t in sorted(r["themes"].items(), key=lambda kv: -abs(kv[1]["同日"]["r"])):
        print(f"  {name:14}{t['count']:6} " + " | ".join(f"{k} {t[k]['r']:+.2f}{'**' if t[k]['p_all'] < .05 else '* ' if t[k]['p'] < .05 else '  '}" for k in KEYS))


def discover():
    news, px, topics, full = load()
    print("1回の検索の上限に当たった割合:", {f"{a}-{b}": f"{v:.0%}" for (a, b), v in full.items()})
    cand, themes, n = [], [], 0
    for mk, m in MARKETS.items():
        ns = news[m["lang"]]
        r = analyse(mk, ns, px, THEMES[mk], SEEK, topics)
        themes.append(r)
        table(r)
        w = analyse(mk, ns, px, tokens(ns, m["lang"]), SEEK)
        for src in (r, w):
            for name, t in src["themes"].items():
                for k in AFTER:
                    n += 1
                    if t[k]["p"] < .05:
                        cand.append(dict(market=mk, name=name, key=k, r=t[k]["r"], p=t[k]["p"], p_all=t[k]["p_all"]))
        print(f"  機械的に選んだ単語 {len(w['themes'])}語。同日に強いもの: " + "、".join(f"{x[2:]} {t['同日']['r']:+.2f}" for x, t in sorted(w["themes"].items(), key=lambda kv: -abs(kv[1]["同日"]["r"]))[:12]))
    CAND.write_text(json.dumps(cand, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "words" / "discover.json").write_text(json.dumps(themes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n試した組み合わせ {n}、候補(p<0.05) {len(cand)}。関係が何もなくても約 {n * .05:.0f} は出る。全話題の補正後も残るもの {sum(c['p_all'] < .05 for c in cand)}")


def confirm():
    cand = json.loads(CAND.read_text(encoding="utf-8"))
    news, px, topics, _ = load()
    res, themes = [], []
    for mk, m in MARKETS.items():
        ns = news[m["lang"]]
        r, w = analyse(mk, ns, px, THEMES[mk], CHECK, topics), analyse(mk, ns, px, tokens(ns, m["lang"]), CHECK)
        themes.append(r)
        table(r)
        for c in cand:
            if c["market"] == mk:
                t = {**r["themes"], **w["themes"]}[c["name"]][c["key"]]
                one = t["p"] / 2 if t["r"] * c["r"] > 0 else 1 - t["p"] / 2   # 向きまで決めてあるので片側
                res.append({**c, "r2": t["r"], "p2": one, "p2_adj": min(1, one * len(cand))})
    res.sort(key=lambda c: c["p2"])
    same = sum(c["r"] * c["r2"] > 0 for c in res)
    print(f"\n候補 {len(res)} のうち、向きが同じ {same}(偶然なら約半分)、補正なしで p<0.05 {sum(c['p2'] < .05 for c in res)}(偶然なら約 {len(res) * .05:.1f})、確認できた(補正後) {sum(c['p2_adj'] < .05 for c in res)}")
    for c in res[:12]:
        print(f"  {c['market']:5} {c['name']} {c['key']}: 探す {c['r']:+.2f} → 確かめる {c['r2']:+.2f} p={c['p2']:.3f} 補正後 {c['p2_adj']:.2f}")
    (DATA / "words" / "confirm.json").write_text(json.dumps(dict(candidates=res, themes=themes), ensure_ascii=False, indent=1), encoding="utf-8")


GROUPS = {"金融政策": ["利上げ", "利下げ", "金利上昇", "国債・財政", "FRB議長"], "雇用・賃金": ["賃上げ・給与", "雇用削減・失業", "雇用統計"], "物価・資源": ["物価・インフレ", "原油高"],
          "為替": ["円安", "円高", "為替介入"], "業績・企業": ["決算・業績", "自社株買い・増配", "AI・半導体"], "地政学・政治": ["中東・戦争", "関税・貿易", "選挙・政局"],
          "投資家の気分": ["景気後退", "バブル・過熱", "懸念・警戒", "期待・好感"], "値動きの言葉": ["最高値", "急落・暴落", "急騰・急反発"]}
PERIODS = {"2025前半": ("2025-01-01", "2025-06-30"), "2025後半": ("2025-07-01", "2025-12-31"), "2026前半": ("2026-01-01", "2026-06-30"), "2026後半": ("2026-07-01", "2026-12-31")}


def ordered(names):
    """話題のまとまり順。専用の検索の分は、元の話題の次に置く。"""
    for g, ns in GROUPS.items():
        for n in ns:
            for x in (n, n + "(専用)"):
                if x in names:
                    yield g, x


def periods():
    news, px, topics, _ = load()
    out = {}
    for mk, m in MARKETS.items():
        by = {p: analyse(mk, news[m["lang"]], px, THEMES[mk], span, topics) for p, span in {**PERIODS, "全期間": ("2025-01-01", "2026-12-31")}.items()}
        out[mk] = by
        print(f"\n{mk} 使えた日数(同日) " + " ".join(f"{p} {r['n_同日']}" for p, r in by.items()))
        for g, n in ordered(by["全期間"]["themes"]):
            cell = lambda k: " ".join(f"{r['themes'][n][k]['r']:+.2f}{'*' if r['themes'][n][k]['p'] < .05 else ' '}" for r in by.values())
            print(f"  {g} {n:14}{by['全期間']['themes'][n]['count']:6} 前(全) {by['全期間']['themes'][n]['前']['r']:+.2f}{'*' if by['全期間']['themes'][n]['前']['p'] < .05 else ' '} | 同日 {cell('同日')} | 後1日 {cell('後1日')} | 後5日 {cell('後5日')}")
    (DATA / "words" / "periods.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def sectors():
    news, _, topics, _ = load()
    sec = json.loads((DATA / "words" / "sectors.json").read_text(encoding="utf-8"))
    jobs = [(lang, n, "TOPIX" if lang == "ja" else "SP500") for lang in sec for n in sec[lang]]
    out, cand, tried = {}, [], 0
    for lang, n, mk in jobs:
        px = {MARKETS[mk]["symbol"]: sec[lang][n]}   # 業種の値動きを、その国の市場の代わりに入れる
        a, b, full = (analyse(mk, news[lang], px, THEMES[mk], s, topics) for s in (SEEK, CHECK, ("2025-01-01", "2026-12-31")))
        out[f"{lang}-{n}"] = full
        for t in a["themes"]:
            for k in ("後1日", "後5日"):
                tried += 1
                x, y = a["themes"][t][k], b["themes"][t][k]
                if x["p"] < .05:
                    cand.append(dict(country=lang, sector=n, name=t, key=k, r=x["r"], r2=y["r"], p2=y["p"] / 2 if x["r"] * y["r"] > 0 else 1 - y["p"] / 2))
    cand.sort(key=lambda c: c["p2"])
    print(f"試した {tried}、候補 {len(cand)}(偶然なら約 {tried * .05:.0f})、向きが同じ {sum(c['r'] * c['r2'] > 0 for c in cand)}、補正なし p<0.05 {sum(c['p2'] < .05 for c in cand)}(偶然なら約 {len(cand) * .05:.0f})、確認できた(補正後) {sum(c['p2'] * len(cand) < .05 for c in cand)}")
    for c in cand[:8]:
        print("  ", c)
    for lang in sec:
        rows = [(abs(t["同日"]["r"]), s[3:], n, t["同日"]["r"], t["同日"]["p_all"]) for s, r in out.items() if s[:2] == lang for n, t in r["themes"].items()]
        print(lang, "同日に強い組: " + "、".join(f"{s}×{n} {r:+.2f}" for _, s, n, r, p in sorted(rows, reverse=True)[:22] if p < .05))
        for n in ("利上げ", "金利上昇", "円安", "円高", "賃上げ・給与(専用)", "雇用削減・失業(専用)", "AI・半導体", "原油高", "関税・貿易(専用)"):
            v = sorted(((r["themes"][n]["同日"]["r"], s[3:], r["themes"][n]["同日"]["p_all"]) for s, r in out.items() if s[:2] == lang and n in r["themes"]), reverse=True)
            if v:
                print(f"   {n}: " + " ".join(f"{s}{r:+.2f}{'**' if p < .05 else ''}" for r, s, p in v))
    (DATA / "words" / "sectors-result.json").write_text(json.dumps(dict(candidates=cand, full=out), ensure_ascii=False), encoding="utf-8")


def events():
    px, rng = json.loads((DIR / "prices.json").read_text(encoding="utf-8")), np.random.default_rng(0)
    for name, days, lag in (("日銀の発表日", BOJ, 0), ("FOMC の発表日", FOMC, 1)):
        for mk, m in MARKETS.items():
            rows = [r for r in px[m["symbol"]] if r["date"] >= "2025-01-01"]
            y = np.abs(targets(rows)["同日"])
            ds = [r["date"] for r in rows]
            # FOMC の結果は日本の翌朝に出るので、日本市場は次の取引日を見る
            hit = {next((i for i, x in enumerate(ds) if (x > d if lag and mk != "SP500" else x >= d)), None) for d in days} - {None, 0}
            hit = np.array(sorted(i for i in hit if not np.isnan(y[i])))
            rest = np.array([i for i in range(1, len(y)) if i not in set(hit) and not np.isnan(y[i])])
            diff, allv = y[hit].mean() - y[rest].mean(), y[~np.isnan(y)]
            null = [(lambda q: q[:len(hit)].mean() - q[len(hit):].mean())(rng.permutation(allv)) for _ in range(5000)]
            print(f"{name} {mk:5} {len(hit)}回: 値動きの大きさ {y[hit].mean():.2%}、ほかの日 {y[rest].mean():.2%}、偶然の確率 {np.mean(np.array(null) >= diff):.3f}")


if __name__ == "__main__":
    {"discover": discover, "confirm": confirm, "sectors": sectors, "periods": periods, "events": events}[sys.argv[1]]()
