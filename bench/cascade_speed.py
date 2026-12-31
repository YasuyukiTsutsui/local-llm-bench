"""Nemotron Cascade 3 の速度と VRAM を、RAM に置く層の数を変えて測る。1回の実行で1構成(約1分)。

  python bench/cascade_speed.py --ncmoe 23
結果は results/cascade3/speed.jsonl に足していく。GPU を取り合うので、同時に動かさない。
"""
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts")]
from check import VramPeak, ask, vram_mib  # noqa: E402
from config import ROOT, Config, parser  # noqa: E402
from serve import running  # noqa: E402

CODE = "Python で、区間のリストを受け取り、重なる区間をまとめて返す関数 merge_intervals と、その pytest のテストを書いてください。"
PROSE = "日本の四季それぞれの魅力を、600字程度の日本語の文章で紹介してください。"


def long_prompt():
    """約1.2万トークンの資料。番号を1つ拾わせ、長い入力でも読めているかを見る。"""
    rows = [f"記録{i:04d}: 担当者{i % 37}、部品番号 P-{(i * 7919) % 100000:05d}、数量 {(i * 31) % 97}" for i in range(330)]
    return "\n".join(rows) + "\n\n記録0217 の部品番号だけを答えてください。", f"P-{(217 * 7919) % 100000:05d}"


def main():
    p = parser(__doc__)
    p.add_argument("--ncmoe", type=int, required=True)
    p.add_argument("--ctx", type=int, default=65536)
    a = p.parse_args()
    cfg = Config()
    m = cfg.model(a.model or "cascade3-q4ks")
    args = m.settings["extra_args"] = list(m.settings["extra_args"])
    args[args.index("--n-cpu-moe") + 1] = a.ncmoe
    m.settings["ctx"] = a.ctx
    long_q, want = long_prompt()
    before, rows = vram_mib(), {}
    with VramPeak() as v, running(cfg, m) as (load_s, _):
        loaded = vram_mib()
        ask(cfg.base_url, "こんにちは", max_tokens=16)   # 初回だけ遅い分を混ぜない
        for name, q, n in (("code", CODE, 1200), ("prose", PROSE, 1200), ("long", long_q, 1200)):
            r = ask(cfg.base_url, q, max_tokens=n)
            t = r["timings"] or {}
            rows[name] = {"tps": t.get("predicted_per_second"), "n": t.get("predicted_n"), "prompt_n": t.get("prompt_n"),
                          "prompt_tps": t.get("prompt_per_second"), "first_s": r["first_token_s"], "total_s": r["total_s"],
                          "finish": r["finish_reason"], "answer": r["answer"], "reasoning": r["reasoning"]}
            print(f"[{name}] 生成 {rows[name]['tps'] or 0:.1f} token/s({rows[name]['n']})/ 読み込み {rows[name]['prompt_tps'] or 0:.0f} token/s"
                  f"({rows[name]['prompt_n']})/ 全体 {r['total_s']:.1f}s / {r['finish_reason']}", flush=True)
    rec = {"time": datetime.now().isoformat(timespec="seconds"), "model": m.name, "ncmoe": a.ncmoe, "ctx": a.ctx, "load_s": load_s,
           "vram_mib": {"before": before, "loaded": loaded, "peak": v.peak}, "long_ok": want in rows["long"]["answer"], "rows": rows}
    out = ROOT / "results" / "cascade3"
    out.mkdir(parents=True, exist_ok=True)
    with (out / "speed.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"ncmoe {a.ncmoe}: 起動 {load_s:.0f}s / VRAM {before} → {loaded} → 最大 {v.peak} MiB / 番号拾い {'正解' if rec['long_ok'] else '不正解'}")


if __name__ == "__main__":
    main()
