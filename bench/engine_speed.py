"""推論エンジンの速度比べ。同じ問題を OpenAI 互換の窓口へ送り、手元の時計で測る(エンジンの自己申告は使わない)。

  python bench/engine_speed.py --tag llama-plain                       # config.toml の llama.cpp を起動して測る
  python bench/engine_speed.py --tag llama-ngram --extra=--spec-type --extra=ngram-mod
  python bench/engine_speed.py --tag other --url http://127.0.0.1:9000 --name <モデル名>   # 起動済みの別エンジン
"""
import argparse
import ast
import base64
import json
import re
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from check import IMAGE_Q, VramPeak, vram_mib  # noqa: E402
from config import Config  # noqa: E402
from serve import running  # noqa: E402

FIELDS = ["name", "email", "phone", "city", "country", "plan", "status", "note"]
SOURCE = "class Customer:\n    def __init__(self, row):\n" + "".join(f"        self.{f} = row['{f}']\n" for f in FIELDS) + "".join(
    f"\n    def get_{f}(self):\n        value = self.{f}\n        if value is None:\n            return ''\n        return str(value).strip()\n" for f in FIELDS)


def code_of(text):
    m = re.findall(r"```(?:python|json)?\s*\n(.*?)```", text, re.S)
    return m[-1] if m else text


def ok_prose(t):
    return len(t) >= 300


def ok_code(t):
    env = {}
    exec(code_of(t), env)      # 自分で用意した問題への短い答え。関数を1つ呼ぶだけ
    f = env["merge_intervals"]
    return f([[5, 6], [1, 3], [2, 4]]) == [[1, 4], [5, 6]] and f([]) == [] and f([[1, 2], [2, 3]]) == [[1, 3]]


def ok_edit(t):
    want = ast.dump(ast.parse(SOURCE.replace("get_phone", "get_phone_number")))
    return ast.dump(ast.parse(code_of(t))) == want


def ok_json(t):
    rows = json.loads(code_of(t))
    return [r["id"] for r in rows] == list(range(1, 21)) and all(r["square"] == r["id"] ** 2 and r["even"] == (r["id"] % 2 == 0) for r in rows)


def ok_image(t):
    return bool(t.strip())     # 中身は人が見る


CASES = {
    "文章": ("日本の四季それぞれの魅力を、旅行者に向けて600字程度の文章で紹介してください。", ok_prose),
    "コード生成": ("区間のリスト [[start, end], ...] を受け取り、重なる区間や端が接する区間をまとめ、開始順のリストのリストで返す Python の関数 merge_intervals(intervals) を書いてください。空のリストなら空のリストを返し、入力は変更しないこと。コードブロック1つで答えてください。", ok_code),
    "コード編集": (f"次のコードの get_phone というメソッド名だけを get_phone_number に変え、ほかは一切変えずに、全文をコードブロック1つで返してください。\n\n```python\n{SOURCE}```", ok_edit),
    "構造化出力": ('id が1から20までの JSON 配列を出力してください。各要素は {"id": 数, "square": id の2乗, "even": 偶数なら true} です。コードブロック1つで、省略せずに答えてください。', ok_json),
    "画像": (IMAGE_Q, ok_image),
}


def ask(url, name, text, image, seed, d):
    content = [{"type": "text", "text": text}]
    if image:
        b64 = base64.b64encode((ROOT / "images/check.png").read_bytes()).decode()
        content.insert(0, {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    body = {"model": name, "messages": [{"role": "user", "content": content}], "stream": True, "stream_options": {"include_usage": True},
            "max_tokens": 3000, "seed": seed, "cache_prompt": False, "reasoning_effort": "low",
            "temperature": d["temperature"], "top_p": d["top_p"], "top_k": d["top_k"], "min_p": d["min_p"]}
    req = urllib.request.Request(url + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0, first, last, answer, usage, end = time.perf_counter(), None, None, "", {}, None
    with urllib.request.urlopen(req, timeout=600) as r:
        for line in r:
            if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                continue
            m = json.loads(line[6:])
            if "error" in m:
                raise RuntimeError(m["error"])
            usage = m.get("usage") or usage
            for c in m.get("choices", []):
                end = c.get("finish_reason") or end
                delta = c.get("delta", {})
                if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):
                    last = time.perf_counter()
                    first = first or last
                    answer += delta.get("content") or ""
    n = usage.get("completion_tokens", 0)
    return {"tokens": n, "ttft_s": first - t0, "total_s": last - t0, "tps": (n - 1) / (last - first) if last > first else None,
            "finish": end, "answer": answer}


def measure(url, name, reps, d, images, first=0):
    ask(url, name, "こんにちは", False, 1, d)          # 初回だけ遅い分を除く
    rows = []
    for rep in range(first, first + reps):                            # 種類を1巡ずつ回し、時間による偏りを散らす
        for case, (q, check) in CASES.items():
            if case == "画像" and (not images or rep >= 2):   # 画像は CPU 処理で1回20秒近い
                continue
            r = ask(url, name, q, case == "画像", 100 + rep, d)
            try:
                r["ok"] = r["finish"] == "stop" and bool(check(r["answer"]))
            except Exception as e:
                r["ok"], r["why"] = False, f"{type(e).__name__}: {e}"
            rows.append({"case": case, "rep": rep, **r})
            print(f"{case} #{rep} {r['tokens']} token / 最初 {r['ttft_s']:.2f}s / {r['tps'] or 0:.1f} token/s / {'○' if r['ok'] else '×'}", flush=True)
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tag", required=True)
    p.add_argument("--model", default="unsloth-iq3m")
    p.add_argument("--url")
    p.add_argument("--name")
    p.add_argument("--reps", type=int, default=3)
    p.add_argument("--first", type=int, default=0, help="何巡目から始めるか(乱数の種が変わる)")
    p.add_argument("--ctx", type=int, default=8192)
    p.add_argument("--no-image", action="store_true")
    p.add_argument("--gguf", help="config.toml にないモデルファイルを llama.cpp で測るときの場所")
    p.add_argument("--fresh", action="store_true", help="1巡ごとにサーバーを起動し直す。前の答えを覚えて速くなる方式(ngram-mod など)を、初めての問題として測る")
    p.add_argument("--extra", action="append", default=[])
    a = p.parse_args()
    cfg = Config()
    m = cfg.model(a.model)
    if a.gguf:
        m.files = [("", "", Path(a.gguf))]
        m.path, m.mmproj, m.name = Path(a.gguf), None, Path(a.gguf).stem
    before = vram_mib()
    with VramPeak() as v:
        if a.url:
            load, rows = None, measure(a.url.rstrip("/"), a.name or a.model, a.reps, m.settings, not a.no_image, a.first)
        else:
            m.settings.update(ctx=a.ctx, mmproj_gpu=False, reasoning_effort="low", extra_args=[*m.settings["extra_args"], *a.extra])
            rows = []
            for first in range(a.first, a.first + a.reps) if a.fresh else [a.first]:
                with running(cfg, m) as (load, _):
                    rows += measure(cfg.base_url, m.name, 1 if a.fresh else a.reps, m.settings, not a.no_image, first)
    out = ROOT / "results/engine-speed"
    out.mkdir(exist_ok=True)
    (out / f"{a.tag}-{datetime.now():%Y%m%d-%H%M%S}.json").write_text(json.dumps(
        {"tag": a.tag, "model": a.name or m.name, "extra": a.extra, "ctx": a.ctx, "fresh": a.fresh, "load_s": load, "vram_before": before, "vram_peak": v.peak, "rows": rows},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n[{a.tag}] VRAM {before} → 最大 {v.peak} MiB")
    for case in CASES:
        g = [r for r in rows if r["case"] == case]
        if g:
            s = [r["tps"] for r in g if r["tps"]]
            print(f"{case}: 中央値 {statistics.median(s):.1f}(幅 {min(s):.1f}〜{max(s):.1f}) token/s / 最初 {statistics.median(r['ttft_s'] for r in g):.2f}s / 正解 {sum(r['ok'] for r in g)}/{len(g)}")


if __name__ == "__main__":
    main()
