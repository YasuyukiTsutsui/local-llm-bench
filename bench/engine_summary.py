"""bench/engine_compare.py の結果を、構成ごとの中央値(最小-最大)で並べる。"""
import glob
import json
import statistics as st
from pathlib import Path

CASES = ["文章", "コード生成", "コード編集", "構造化出力"]
for n in ("llama-none", "llama-pattern", "strata-none", "strata-pattern", "strata-default"):
    d = [json.loads(Path(f).read_text(encoding="utf-8")) for f in sorted(glob.glob(str(Path(__file__).parent.parent / f"results/engine-speed/cmp-{n}-*.json")))]
    rows = [r for x in d for r in x["rows"]]
    if not rows:
        continue
    print(f"{n}: {len(d)}巡 / 正解 {sum(r['ok'] for r in rows)}/{len(rows)} / VRAM 最大 {max(x['vram_peak'] for x in d)} MiB")
    for label, f in (("生成中", lambda r: r["tps"]), ("待ち時間込み", lambda r: r["tokens"] / r["total_s"])):
        v = [[f(r) for r in rows if r["case"] == c] for c in CASES]
        print("  " + label, " / ".join(f"{c} {st.median(x):.1f}({min(x):.0f}-{max(x):.0f})" for c, x in zip(CASES, v)))
