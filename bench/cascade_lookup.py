"""約1万トークンの表から番号を拾えるかを、同じ20問で比べる。1回の実行で1モデル。

  python bench/cascade_lookup.py --model cascade3-q4ks
  python bench/cascade_lookup.py --model unsloth-iq3m
似た番号(0217 と 0277 など)の取り違えを見る。結果は results/cascade3/lookup.jsonl に足していく。
"""
import json
import random
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts")]
from config import ROOT, Config, parser  # noqa: E402
from serve import running  # noqa: E402

N = 330
PART = {i: f"P-{(i * 7919) % 100000:05d}" for i in range(N)}
TABLE = "\n".join(f"記録{i:04d}: 担当者{i % 37}、部品番号 {PART[i]}、数量 {(i * 31) % 97}" for i in range(N))


def main():
    p = parser(__doc__)
    p.add_argument("--count", type=int, default=20)
    a = p.parse_args()
    cfg = Config()
    m = cfg.model(a.model or "cascade3-q4ks")
    m.settings["ctx"], m.mmproj = 32768, None
    picks, rows = random.Random(20261231).sample(range(N), a.count), []
    with running(cfg, m):
        for i in picks:
            body = {"messages": [{"role": "system", "content": "次の表を使って質問に答えてください。\n\n" + TABLE},
                                 {"role": "user", "content": f"記録{i:04d} の部品番号だけを答えてください。"}],
                    "max_tokens": 4096, "cache_prompt": True}
            req = urllib.request.Request(cfg.base_url + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
            t0 = time.perf_counter()
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.load(r)
            c = d["choices"][0]
            answer = c["message"].get("content") or ""
            got = re.findall(r"P-\d{5}", answer)
            wrong = next((k for k, v in PART.items() if got and v == got[-1]), None)
            rows.append({"record": i, "want": PART[i], "answer": answer[:200], "ok": bool(got) and got[-1] == PART[i],
                         "mixed_up_with": None if got and got[-1] == PART[i] else wrong, "finish": c["finish_reason"],
                         "tokens": d["usage"]["completion_tokens"], "s": round(time.perf_counter() - t0, 1)})
            x = rows[-1]
            print(f"{i:04d} {'○' if x['ok'] else '×'} {x['s']}s {x['tokens']}tok" + ("" if x["ok"] else f" → 実際に答えたのは記録 {wrong}: {answer[:60]!r}"), flush=True)
    out = ROOT / "results" / "cascade3"
    out.mkdir(parents=True, exist_ok=True)
    with (out / "lookup.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), "model": m.name, "settings": m.settings, "rows": rows}, ensure_ascii=False) + "\n")
    print(f"{m.name}: {sum(r['ok'] for r in rows)}/{len(rows)}")


if __name__ == "__main__":
    main()
