"""台帳の予測を自動で採点する。 python stock/score.py

- 予測は「次に始まる取引日の始値から、その次の取引日の始値まで」が対象。始値より前に記録したものだけを使う。
- 上がる確率が50%以上なら持ち、未満なら持たない。予測のない日は、前の状態を続ける。
- 持つ・持たないを変えるたびに片道の手数料を引く。比べる相手は、同じ期間を持ち続けた場合(最初の買いの手数料だけ引く)。
"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from config import Config  # noqa: E402
from ledger import load  # noqa: E402
from market import MARKETS, open_time, prices  # noqa: E402


def score(market, preds, rows, cost, min_days=400):
    """preds: [{made_at, prob_up}]、rows: 古い順の価格。"""
    preds = sorted(preds, key=lambda p: p["made_at"])
    opens = [open_time(market, r["date"]) for r in rows]
    by_day = {}
    for p in preds:   # 記録のあと最初に始まる取引日にあてる。同じ日に複数あれば最後のもの
        i = next((i for i, o in enumerate(opens) if o > datetime.fromisoformat(p["made_at"])), None)
        if i is not None:
            by_day[i] = p["prob_up"]
    out = {"market": market, "recorded": len(preds), "scored": 0, "missing": 0}
    if not by_day:
        return out
    eq = 1.0
    hold, pos, hits, brier, prev_hits, n, trades = 1 - cost, 0, 0, 0.0, 0, 0, 0
    first = min(by_day)
    for i in range(first, len(rows) - 1):
        ret = (rows[i + 1]["open"] + rows[i + 1]["div"]) / rows[i]["open"] - 1
        if i in by_day:
            want, up = int(by_day[i] >= 0.5), ret > 0
            n += 1
            hits += want == up
            brier += (by_day[i] - up) ** 2
            if i:
                prev_hits += (rows[i]["open"] + rows[i]["div"] > rows[i - 1]["open"]) == up
        else:
            want = pos
            out["missing"] += 1
        if want != pos:
            eq, trades, pos = eq * (1 - cost), trades + 1, want
        eq *= 1 + ret * pos
        hold *= 1 + ret
    days = len(rows) - 1 - first
    if days < 1:
        return out
    year = lambda v: v ** (245 / days) - 1
    out.update(scored=n, days=days, trades=trades, hit_rate=hits / n, brier=brier / n, prev_day_hit_rate=prev_hits / n,
               net_return=eq - 1, hold_return=hold - 1, excess=eq - hold, annual=year(eq) if days >= 60 else None)
    out["verdict"] = (f"判定にはまだ早い({days}/{min_days}日)" if days < min_days else
                      "合格" if year(eq) > 0.10 and eq > hold else "不合格")
    return out


def main():
    conf = Config().raw["stock"]
    preds = load()
    for mk, m in MARKETS.items():
        mine = [p for p in preds if p["market"] == mk]
        r = score(mk, mine, prices(m["symbol"], "5y"), conf["cost_one_way"], conf["min_days"])
        if not r["scored"]:
            print(f"{mk}: 記録 {r['recorded']}件。採点できる結果はまだない")
            continue
        print(f"{mk}: {r['verdict']} / 採点 {r['scored']}日(予測なし {r['missing']}日) 的中 {r['hit_rate']:.0%}(前日と同じ向きなら {r['prev_day_hit_rate']:.0%})"
              f" Brier {r['brier']:.3f}(常に50%なら0.250) / 手数料後 {r['net_return']:+.2%}、持ち続けた場合 {r['hold_return']:+.2%}、差 {r['excess']:+.2%} / 売買 {r['trades']}回")


if __name__ == "__main__":
    main()
