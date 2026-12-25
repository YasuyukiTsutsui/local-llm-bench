"""3つのハーネスが、本物の2モデルで使えるかを確かめる。計算の誤りを直させ、ファイルが正しくなったかを見る。"""
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from agent import SETUP, prepare  # noqa: E402
from config import Config  # noqa: E402
from netguard import NetGuard  # noqa: E402
from serve import running  # noqa: E402

out, rows = ROOT / "results" / "harness-live.json", []
for name in ("unsloth-iq3m", "chips-iq3m"):
    cfg = Config()
    m = cfg.model(name)
    m.settings.update(ctx=cfg.raw["agents"]["ctx"], reasoning_effort="medium")
    m.mmproj = None
    with running(cfg, m):
        for h in SETUP:
            work = Path(cfg.raw["agents"]["home_dir"]).parent / "live" / f"{name}-{h}-{int(time.time())}"
            work.mkdir(parents=True)
            (work / "price.py").write_text("def with_tax(price):\n    return price * 0.10\n", encoding="utf-8")
            text = "price.py の with_tax は、税率10%の税込み価格(整数、切り捨て)を返すはずですが、間違っています。price.py を直してください。"
            if h == "goose":   # 既定では読む道具がないので、中身を伝える
                text += " 今の中身は次の2行です。\n" + (work / "price.py").read_text(encoding="utf-8")
            t0 = time.time()
            with NetGuard() as g:
                opt = SimpleNamespace(web=False, shell=False, ctx=m.settings["ctx"], prompt=[text])
                cmd, env = prepare(cfg, h, m, cfg.base_url, g.url, opt)
                if h == "goose":   # 無人では確認画面に答えられない。コマンド実行の道具は渡さないまま、書き込みだけ通す
                    env["GOOSE_MODE"] = "auto"
                try:
                    p = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
                    tail, code = (p.stdout + p.stderr).decode("utf-8", "replace")[-600:], p.returncode
                except subprocess.TimeoutExpired:
                    tail, code = "", "時間切れ"
            src = (work / "price.py").read_text(encoding="utf-8")
            rows.append({"model": name, "harness": h, "changed": "0.10\n" not in src, "code": code, "seconds": round(time.time() - t0, 1),
                         "blocked": g.hosts(False), "price.py": src, "tail": tail})
            print(name, h, "書き換えた" if rows[-1]["changed"] else "書き換えていない", code, rows[-1]["seconds"], "秒", flush=True)
            out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
sys.exit(0 if all(r["changed"] for r in rows) else 1)
