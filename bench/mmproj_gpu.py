"""画像処理を CPU と GPU のどちらに置くと速いかを、同じ画像で3回ずつ測る。"""
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from check import VramPeak, ask  # noqa: E402
from config import Config  # noqa: E402
from serve import running  # noqa: E402

rows = []
for name in ("unsloth-iq3m", "chips-iq3m"):
    for gpu in (False, True):
        cfg = Config()
        m = cfg.model(name)
        m.settings["mmproj_gpu"] = gpu
        row = {"model": name, "mmproj_gpu": gpu}
        try:
            with VramPeak() as v, running(cfg, m):
                ask(cfg.base_url, "こんにちは", max_tokens=16)
                rs = [ask(cfg.base_url, "この画像の文字をすべて書き出してください。", ROOT / "images/check.png", 2048) for _ in range(3)]
            row.update(first_token_s=round(statistics.median(r["first_token_s"] for r in rs), 2),
                       tps=round(statistics.median(r["timings"]["predicted_per_second"] for r in rs), 1), vram_peak=v.peak)
        except Exception as e:
            row["error"] = str(e)[:300]
        rows.append(row)
        print(row, flush=True)
(ROOT / "results/mmproj-gpu.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
sys.exit(any("error" in r for r in rows))
