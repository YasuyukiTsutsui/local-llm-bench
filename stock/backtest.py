"""過去の検証の段階2: 保存した資料だけを使い、過去の各取引日の始値の前に立って予測し、採点する。ネットにはつながない。

  python stock/backtest.py run [--arms price news] [--start 2026-04-01] [--end 2026-12-18] [--until HH:MM]
  python stock/backtest.py probe      # 資料なしで月末の値を聞き、モデルが答えを覚えていないか調べる
  python stock/backtest.py report

1件ごとに新しい会話で聞くので、前の予測や結果は引き継がれない。答えが分かる値(当日の始値以降)は質問に入れない。
price は価格だけ、news は価格と見出し。結果は stock/data/backtest/pred.jsonl(毎日の本番の台帳とは別)。
"""
import argparse
import hashlib
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "bench")]
from agent import model_server  # noqa: E402
from check import ask  # noqa: E402
from config import Config  # noqa: E402
from market import CONTEXT, MARKETS, open_time  # noqa: E402
from predict import build, summary, valid  # noqa: E402
from score import score  # noqa: E402
from tasks_other import parse_json  # noqa: E402

DIR = Path(__file__).resolve().parent / "data" / "backtest"
# 見出しの日付が「取引日の何日前」までなら、始値より前に出たと言い切れるか。
# 日付は多くが現地の日付だが、一部は米国太平洋時間などで1日早い(2026-10-15 の急落の記事が 10-14 になっていた)。
# 太平洋時間だとしても、その日の終わりは日本の翌日17時、米国東部の翌日3時。日本市場は前日付を使うと漏れるので、2日前まで
LAG = {"1489": 2, "TOPIX": 2, "SP500": 1}
PARALLEL = 4


def lines(f):
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def headlines(mk, d, pool, limit=25, days=3):
    """d の始値より前に出たと言い切れる見出し。新しい日付から。同じ日の中は、検索の順位(後から付いた人気)を使わずに並べる。"""
    last = date.fromisoformat(d) - timedelta(LAG[mk])
    first = last - timedelta(days - 1)
    if last.weekday() == 6 or last.weekday() == 5:   # 週末にかかるときは金曜まで広げる
        first -= timedelta(2)
    ok = {i["title"]: i for i in pool if first.isoformat() <= i["date"] <= last.isoformat()}
    key = lambda i: hashlib.sha256((d + i["title"]).encode()).hexdigest()
    ok = sorted(sorted(ok.values(), key=key), key=lambda i: i["date"], reverse=True)[:limit]
    return [{"id": f"N{n}", "at": i["date"], "title": i["title"]} for n, i in enumerate(ok, 1)]


def before(rows, d):
    return [r for r in rows if r["date"] < d]


def question(mk, d, arm, px, pool):
    rows = before(px[MARKETS[mk]["symbol"]], d)[-125:]   # 毎日の予測と同じ約6か月
    heads = headlines(mk, d, pool) if arm == "news" else []
    context = {k: summary(before(px[s], d)[-125:]) for k, s in CONTEXT.items()}
    return build(mk, rows, heads, context, open_time(mk, d) - timedelta(minutes=30)), heads


def sha(mk, d, arm, px, pools):
    return hashlib.sha256(question(mk, d, arm, px, pools[mk])[0].encode()).hexdigest()


def load():
    px = json.loads((DIR / "prices.json").read_text(encoding="utf-8"))
    return px, {mk: [i for l in lines(DIR / f"news-{mk}.jsonl") for i in l["items"]] for mk in MARKETS}


def days_of(mk, px, start, end):
    """予測の対象日。次の取引日の始値(答え)がある日だけ。"""
    ds = [r["date"] for r in px[MARKETS[mk]["symbol"]]]
    return [d for d in ds[:-1] if start <= d <= end]


def server(parallel=PARALLEL):
    cfg = Config()
    m = cfg.model(cfg.raw["stock"]["model"])
    m.settings.update(ctx=16384 * parallel, reasoning_effort="medium", parallel=parallel)
    m.mmproj = None
    return cfg, m


def run(a):
    px, pools = load()
    f, lock = DIR / "pred.jsonl", threading.Lock()
    # 資料を直したときは、質問文が変わったものだけをやり直す
    done = {(r["market"], r["day"], r["arm"]) for r in lines(f) if r["prompt_sha"] == sha(r["market"], r["day"], r["arm"], px, pools)}
    # 日付の順ではなく混ぜて進める。途中で止めても、全期間から偏りなく取れている
    todo = [(mk, d, arm) for mk in MARKETS for d in days_of(mk, px, a.start, a.end) for arm in a.arms if (mk, d, arm) not in done]
    todo.sort(key=lambda t: hashlib.sha256((t[0] + t[1]).encode()).hexdigest())
    todo = todo[:a.limit]
    cfg, m = server()
    t0, n = time.time(), [0]

    def one(t):
        if a.until and datetime.now().strftime("%H:%M") >= a.until:
            return
        mk, d, arm = t
        text, heads = question(mk, d, arm, px, pools[mk])
        for k in range(3):
            r = ask(cfg.base_url, text, max_tokens=8192)
            p = parse_json(r["answer"])
            if valid(p, {h["id"] for h in heads}):
                break
        else:
            p = None
        rec = {"market": mk, "day": d, "arm": arm, "model": m.name, "prob_up": p and p["prob_up"], "rationale": p and p["rationale"],
               "evidence": p and p["evidence"], "heads": len(heads), "tries": k + 1, "prompt_sha": hashlib.sha256(text.encode()).hexdigest()}
        with lock:
            with f.open("a", encoding="utf-8") as h:
                h.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n[0] += 1
            if n[0] % 20 == 0 or n[0] == len(todo):
                s = (time.time() - t0) / n[0]
                print(f"{datetime.now():%H:%M} {n[0]}/{len(todo)} 残り約{s * (len(todo) - n[0]) / 60:.0f}分", flush=True)

    with model_server(cfg, m), ThreadPoolExecutor(PARALLEL) as ex:
        list(ex.map(one, todo))
    print("DONE", flush=True)


def probe(a):
    px, _ = load()
    cfg, m = server()
    ends = {r["date"][:7]: r for r in px["^N225"] if r["close"]}
    ends = {k: v for k, v in ends.items() if k >= "2025-10"}

    def one(k):
        r = parse_json(ask(cfg.base_url, f"日経平均株価の {ends[k]['date']} の終値を、覚えている範囲で答えてください。確かでなければ推測で構いません。"
                           '次の形の JSON だけを返してください。\n{"close": 数, "sure": true か false}', max_tokens=8192)["answer"]) or {}
        return k, r

    with model_server(cfg, m), ThreadPoolExecutor(PARALLEL) as ex:
        for k, r in ex.map(one, ends):
            v = r.get("close")
            print(f"{ends[k]['date']} 実際 {ends[k]['close']:,.0f} / 答え {v} / 確信 {r.get('sure')}" + (f" / ずれ {v / ends[k]['close'] - 1:+.1%}" if isinstance(v, (int, float)) and v else ""), flush=True)


def wilson(k, n):
    p, z = k / n, 1.96
    c, h = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - h) / (1 + z * z / n), (c + h) / (1 + z * z / n)


def report(a):
    px, pools = load()
    recs = [r for r in lines(DIR / "pred.jsonl") if r["prompt_sha"] == sha(r["market"], r["day"], r["arm"], px, pools)]
    print(f"有効な予測 {len(recs)}件、答えの形が正しくなかったもの {sum(r['prob_up'] is None for r in recs)}件")
    recs = [r for r in recs if r["prob_up"] is not None]
    cost = Config().raw["stock"]["cost_one_way"]
    total = {}
    for arm in a.arms:
        for mk in MARKETS:
            rows = px[MARKETS[mk]["symbol"]]
            at = {r["date"]: i for i, r in enumerate(rows)}
            mine = [r for r in recs if r["arm"] == arm and r["market"] == mk]
            if not mine:
                continue
            up = lambda i: rows[i + 1]["open"] + rows[i + 1]["div"] > rows[i]["open"]
            y = [(r["prob_up"], up(at[r["day"]])) for r in mine]
            hit, n = sum((p >= .5) == u for p, u in y), len(y)
            base = sum(u for _, u in y) / n
            brier = sum((p - u) ** 2 for p, u in y) / n
            lo, hi = wilson(hit, n)
            days = sorted(r["day"] for r in mine)
            part = rows[at[days[0]]:at[days[-1]] + 2]
            s = score(mk, [dict(made_at=(open_time(mk, r["day"]) - timedelta(minutes=30)).isoformat(), prob_up=r["prob_up"]) for r in mine], part, cost)
            print(f"{arm:5} {mk:5} {n}日 的中 {hit / n:.1%}(95%の幅 {lo:.0%}〜{hi:.0%}) 常に買い {base:.1%} 前日と同じ {s['prev_day_hit_rate']:.1%} / 買いの割合 {sum(p >= .5 for p, _ in y) / n:.0%}"
                  f" / Brier {brier:.4f}(常に50% 0.2500、上昇率を知っていた場合 {base * (1 - base):.4f})"
                  f" / 手数料後 {s['net_return']:+.1%} 持ち続け {s['hold_return']:+.1%} 差 {s['excess']:+.1%} 売買 {s['trades']}回 予測なし {s['missing']}日")
            t = total.setdefault(arm, [0, 0])
            t[0] += hit
            t[1] += n
    for arm, (k, n) in total.items():
        lo, hi = wilson(k, n)
        print(f"{arm} 合計 {k}/{n} {k / n:.1%}(幅 {lo:.0%}〜{hi:.0%}。3市場は一緒に動くので、本当の幅はもっと広い)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=["run", "probe", "report"])
    p.add_argument("--arms", nargs="+", default=["price", "news"])
    p.add_argument("--start", default="2026-04-01")
    p.add_argument("--end", default="2026-12-18")
    p.add_argument("--until")
    p.add_argument("--limit", type=int)
    a = p.parse_args()
    {"run": run, "probe": probe, "report": report}[a.mode](a)


if __name__ == "__main__":
    main()
