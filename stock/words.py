"""見出しの単語と相場の動きの関係を調べる。AI は使わない。 python stock/words.py [--json 出力先]

単語の強さ = その日の見出しのうち、その話題を含む割合が、直前40取引日の平均からどれだけ外れたか(標準偏差いくつ分か)。
- 前: 前日の値動き → 今日の単語(相場が動いたから書かれた)
- 同日: 今日の値動きと今日の単語
- 後: 始値より前に出たと言い切れる単語 → その始値から次の始値まで / 5取引日後の始値まで。これだけが予測に使える
- 揺れ: 「後」と同じ単語 → 次の1日の値動きの大きさ(向きは問わない)
偶然の判定: 単語の系列を時間方向にずらして関係を壊した場合と比べる(値動きの癖は残る)。p は、全話題を同時に試したぶんを補正した値。
話題と判定方法は、結果を見る前の 2026-12-22 に決めた。
"""
import argparse
import json
import re
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from backtest import LAG
from market import MARKETS

DATA = Path(__file__).resolve().parent / "data"
JA = {"利上げ": "利上げ", "利下げ": "利下げ|金融緩和", "賃上げ・給与": "賃上げ|賃金|給与|給料|春闘|ベア|年収", "雇用削減・失業": "人員削減|雇用削減|リストラ|失業|早期退職|解雇",
      "雇用統計": "雇用統計|雇用", "物価・インフレ": "インフレ|物価|CPI", "円安": r"(?<![\d０-９万銭])円安(?!い)", "円高": r"(?<![\d０-９万銭])円高", "為替介入": "介入", "金利上昇": "金利上昇|金利高|利回り上昇|長期金利",
      "中東・戦争": "中東|イラン|イスラエル|戦争|攻撃|停戦|地政学|ウクライナ|ホルムズ", "関税・貿易": "関税|貿易", "AI・半導体": "AI|人工知能|半導体|エヌビディア|キオクシア|アドバンテスト|アドテスト",
      "決算・業績": "決算|業績|増益|減益|上方修正|下方修正", "景気後退": "景気後退|景気悪化|リセッション|不況", "最高値": "最高値", "バブル・過熱": "バブル|過熱|割高", "自社株買い・増配": "自社株買い|増配",
      "選挙・政局": "選挙|政局|首相|自民|内閣", "国債・財政": "国債|財政|減税", "原油高": "原油", "懸念・警戒": "懸念|警戒|不安|リスク", "期待・好感": "期待|好感|楽観", "急落・暴落": "急落|暴落|大幅安|ショック", "急騰・急反発": "急騰|急伸|急反発|大幅高"}
EN = {"利上げ": r"rate hikes?|hikes? rates|rate increases?|raises? rates|hikes?", "利下げ": r"rate cuts?|cuts? rates|cutting rates|easing", "賃上げ・給与": r"wages?|pay growth|salar\w+|earnings growth",
      "雇用削減・失業": r"layoffs?|job cuts|jobless|unemployment|lays? off", "雇用統計": r"jobs report|payrolls?|jobs data|labor market|hiring", "物価・インフレ": r"inflation|cpi|pce|prices",
      "金利上昇": r"yields?|treasur\w+", "中東・戦争": r"iran|israel|war|middle east|ceasefire|strikes?|ukraine|hormuz", "関税・貿易": r"tariffs?|trade (?:war|deal|talks)", "AI・半導体": r"ai|chips?|nvidia|semiconductors?",
      "決算・業績": r"earnings|profits?|results", "景気後退": r"recession|slowdown", "最高値": r"record|all-time high|new highs?", "バブル・過熱": r"bubble|overvalued|valuations?", "自社株買い・増配": r"buybacks?|dividends?",
      "選挙・政局": r"elections?|midterms?|congress|shutdown|supreme court", "国債・財政": r"debt|deficit|tax", "原油高": r"oil|crude", "FRB議長": r"powell|warsh|fed chair", "懸念・警戒": r"fears?|worr\w+|concerns?|risks?|warns?|warning",
      "期待・好感": r"hopes?|optimism|optimistic|cheers?", "急落・暴落": r"plunge\w*|crash\w*|sell-?off|tumbles?|sinks?|correction", "急騰・急反発": r"surges?|soars?|jumps?|rall(?:y|ies)|rebounds?"}
THEMES = {"1489": JA, "TOPIX": JA, "SP500": EN}
KEYS = ["前", "同日", "後1日", "後5日", "揺れ"]


def titles():
    """市場の言葉ごとに {日付: {見出し}}。媒体名は除く。"""
    out = {"ja": defaultdict(set), "en": defaultdict(set)}
    for d in (DATA / "words" / "a", DATA / "words" / "b", DATA / "backtest"):
        for mk, m in MARKETS.items():
            f = d / f"news-{mk}.jsonl"
            for l in f.read_text(encoding="utf-8").splitlines() if f.exists() else ():
                for i in json.loads(l)["items"]:
                    out[m["lang"]][i["date"]].add(re.sub(r"\s+[-|–]\s+[^-|–]+$", "", i["title"]))
    return out


def surprise(raw, back=40):
    """直前 back 日の平均と標準偏差に対する外れ方。先の情報は使わない。"""
    out = np.full(len(raw), np.nan)
    for i in range(back, len(raw)):
        w = raw[i - back:i]
        w = w[~np.isnan(w)]
        if len(w) >= 20 and not np.isnan(raw[i]):
            out[i] = np.clip((raw[i] - w.mean()) / max(w.std(), .01), -4, 4)
    return out


def rank(v):
    r = np.empty(len(v))
    u, inv, n = np.unique(v, return_inverse=True, return_counts=True)
    r = (np.cumsum(n) - (n - 1) / 2)[inv]
    return (r - r.mean()) / (r.std() or 1)


def series(mk, news, rows, flags):
    """話題ごとの割合。a: 日付がその取引日(前の取引日より後)の見出し / b: その始値より前と言い切れる見出し"""
    ds = [r["date"] for r in rows]
    shift = lambda d, n: (date.fromisoformat(d) - timedelta(n)).isoformat()
    def share(lo, hi):
        f = [flags[x] for x in days[bisect_right(days, lo):bisect_right(days, hi)]]
        f = np.vstack(f) if f else np.zeros((0, 1))
        return f.mean(0) if len(f) >= 8 else None
    days = sorted(news)
    k = len(next(iter(flags.values()))[0])
    a, b = np.full((len(ds), k), np.nan), np.full((len(ds), k), np.nan)
    for i in range(1, len(ds)):
        for m, lag in ((a, 0), (b, LAG[mk])):
            if (v := share(shift(ds[i - 1], lag), shift(ds[i], lag))) is not None:
                m[i] = v
    return a, b


def targets(rows):
    o, c = (np.array([r[k] if r[k] else np.nan for r in rows], float) for k in ("open", "close"))
    div = np.array([r["div"] for r in rows])
    n = len(rows)
    t = {k: np.full(n, np.nan) for k in KEYS}
    t["同日"][1:] = (c[1:] + div[1:]) / c[:-1] - 1
    t["前"][1:] = t["同日"][:-1]
    t["後1日"][:-1] = (o[1:] + div[1:]) / o[:-1] - 1
    t["後5日"][:-5] = o[5:] / o[:-5] - 1
    t["揺れ"] = np.abs(t["後1日"])
    return t


def test(x, y):
    """x: 日×話題、y: 日。(相関, 補正なし p, 全話題ぶんを補正した p, 前半と後半の相関, 件数)"""
    ok = ~np.isnan(y) & ~np.isnan(x).any(1)
    x, y = x[ok], y[ok]
    n = len(y)
    X, Y = np.column_stack([rank(c) for c in x.T]), rank(y)
    r = X.T @ Y / n
    null = np.array([np.abs(np.roll(X, s, 0).T @ Y / n) for s in range(20, n - 20)])
    p = (1 + (null >= np.abs(r)).sum(0)) / (1 + len(null))
    pm = (1 + (null.max(1)[:, None] >= np.abs(r)).sum(0)) / (1 + len(null))
    half = [np.array([rank(c) for c in x[s].T]) @ rank(y[s]) / len(y[s]) for s in (slice(0, n // 2), slice(n // 2, n))]
    top = np.array([y[c >= 1].mean() - y[c < 1].mean() if (c >= 1).sum() >= 10 else np.nan for c in x.T])
    return r, p, pm, half, top, (x >= 1).sum(0), n


def topic_counts():
    """専用の検索で集めた話題の {(言葉, 話題): {日付: 件数}} と、上限100件に当たった検索の割合。"""
    out, full = {}, {}
    for f in sorted((DATA / "words").glob("topic-*.jsonl")):
        lang, name = f.stem[6:].split("-", 1)
        c, ls = defaultdict(set), [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()]
        for l in ls:
            for i in l["items"]:
                c[i["date"]].add(i["title"])
        out[lang, name] = {d: len(v) for d, v in c.items()}
        full[lang, name] = sum(len(l["items"]) >= 95 for l in ls) / max(len(ls), 1)
    return out, full


def topic_series(mk, rows, counts):
    """1日あたりの件数(対数)。a と b の意味は series と同じ。"""
    ds, days = [r["date"] for r in rows], None
    a, b = np.full(len(ds), np.nan), np.full(len(ds), np.nan)
    day = lambda d, n: date.fromisoformat(d) - timedelta(n)
    for i in range(1, len(ds)):
        for m, lag in ((a, 0), (b, LAG[mk])):
            lo, hi = day(ds[i - 1], lag), day(ds[i], lag)
            m[i] = np.log1p(sum(counts.get((lo + timedelta(k)).isoformat(), 0) for k in range(1, (hi - lo).days + 1)) / (hi - lo).days)
    return a, b


def analyse(mk, news, px, pats, span=("2025-01-01", "2026-12-31"), topics=None):
    rows = px[MARKETS[mk]["symbol"]]
    lo = min(news)
    rows = [r for r in rows if r["date"] >= lo]
    rx = [re.compile(p if MARKETS[mk]["lang"] == "ja" else rf"\b(?:{p})\b", re.I if MARKETS[mk]["lang"] == "en" else 0) for p in pats.values()]
    flags = {d: np.array([[bool(q.search(t)) for q in rx] for t in ts]) for d, ts in news.items()}
    a, b = series(mk, news, rows, flags)
    a, b = (np.column_stack([surprise(c) for c in m.T]) for m in (a, b))
    t, names = targets(rows), list(pats)
    for (lang, name), c in (topics or {}).items():
        if lang == MARKETS[mk]["lang"]:
            ta, tb = topic_series(mk, rows, c)
            a, b = np.column_stack([a, surprise(ta)]), np.column_stack([b, surprise(tb)])
            names.append(name + "(専用)")
    keep = np.array([span[0] <= r["date"] <= span[1] for r in rows])   # 基準の40日は期間の前も使う
    if span[1] < rows[-1]["date"]:   # 5日後の値動きが、次の期間に入らないようにする
        keep[np.flatnonzero(keep)[-6:]] = False
    total = sum(len(f) for f in flags.values())
    count = sum(f.sum(0) for f in flags.values())
    count = [*count, *(sum(c.values()) for (l, _), c in (topics or {}).items() if l == MARKETS[mk]["lang"])]
    out = {"market": mk, "titles": total, "from": span[0], "to": span[1], "themes": {n: {"count": int(c)} for n, c in zip(names, count)}}
    for k in KEYS:
        r, p, pm, half, top, hot, n = test((a if k in ("前", "同日") else b)[keep], t[k][keep])
        out["n_" + k] = n
        for i, name in enumerate(names):
            out["themes"][name][k] = dict(r=round(float(r[i]), 3), p=round(float(p[i]), 4), p_all=round(float(pm[i]), 4), first=round(float(half[0][i]), 3),
                                          second=round(float(half[1][i]), 3), hot_diff=None if np.isnan(top[i]) else round(float(top[i]), 5), hot_days=int(hot[i]))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json")
    a = p.parse_args()
    news, px = titles(), json.loads((DATA / "backtest" / "prices.json").read_text(encoding="utf-8"))
    res = []
    for mk in MARKETS:
        r = analyse(mk, news[MARKETS[mk]["lang"]], px, THEMES[mk])
        res.append(r)
        print(f"\n{mk} {r['from']}〜{r['to']} 見出し {r['titles']}件 日数 " + " ".join(f"{k}{r['n_' + k]}" for k in KEYS))
        for name, t in sorted(r["themes"].items(), key=lambda kv: -abs(kv[1]["同日"]["r"])):
            print(f"  {name:12}{t['count']:5}件 " + " | ".join(f"{k} {t[k]['r']:+.2f}{'**' if t[k]['p_all'] < .05 else '*' if t[k]['p'] < .05 else '  '}({t[k]['first']:+.2f}/{t[k]['second']:+.2f})" for k in KEYS))
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
