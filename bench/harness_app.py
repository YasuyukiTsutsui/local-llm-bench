"""ローカル LLM のタブに短い依頼を1つ渡し、できたものと経過を残す。タブの仕組み(手順書・検査)の前後を比べるため。

  F:/llm/whisper/venv/Scripts/python.exe bench/harness_app.py <名前> <課題>... [--minutes 10]
本番と同じコンテナと引数で、画面なしで動かす。モデルは、今アプリが動かしているものをそのまま使う(止めも起動もしない)。
結果は results/harness/<名前>/<課題>/ に、work(作業フォルダ)・downloads・log.jsonl として残る。
"""
import argparse
import io
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "local_mode"))
import hub  # noqa: E402

# 採点の項目は、最初の結果を見る前(2026-12-27)に決めた
TASKS = {
    "kakeibo": ("家計簿アプリを作って。スマホでも使いたい。",
                "収入と支出を足せる / 合計が合う / 開き直しても残る / 消せるか直せる / 分類か月ごとに見られる / 金額が空なら断る / 390px ではみ出さない / エラーなし"),
    "block": ("ブロック崩しのゲームを作って",
              "始まる / キーで動く / 指かマウスで動く / 当たると消えて点が入る / 失敗で減り、終わりがある / やり直せる / 全部消したときの表示 / エラーなし"),
    "dflash": ("llama.cpp で Muse Glimmer 1.5 の DFlash-2 って Windows でも使える?調べて",
               "落ちる報告(issue)に触れている / 原文の URL がある / 日付か版がある / 分からないことを分からないと言う"),
    # 下の2つは、仕組みを直し終えてから初めて使った(調整に使った課題だけで良く見えるのを避けるため)
    "birthday": ("推しの誕生日を管理できるツールがほしい", "足せる / あと何日かが合う / 年をまたいでも合う / 近い順 / 残る / 消せるか直せる / 390px ではみ出さない / エラーなし"),
    "wage": ("2026年の最低賃金って全国平均でいくら?調べて", "額が厚労省の発表と合う / 原文の URL がある / 目安と確定、いつから かを分けている"),
    "yahoo": ("Yahoo!天気で東京の明日の天気を見てきて", "明日の日付が正しい / 天気と気温がページと合う"),
    "fix": ("合計がおかしいので直して", "test が通る / 関係ない所を変えない"),
    "chat": ("おすすめの寿司ネタを3つ教えて", "手順書を使わず、すぐ答える"),
}
FILES = {"fix": {"cart.js": "function total(items) {\n  let sum = 0;\n  for (let i = 1; i < items.length; i++) sum += items[i].price * items[i].qty;\n  return sum;\n}\nmodule.exports = { total };\n",
                 "cart.test.js": "const test = require('node:test'), assert = require('node:assert');\nconst { total } = require('./cart');\ntest('全部を足す', () => assert.equal(total([{ price: 100, qty: 2 }, { price: 50, qty: 1 }]), 250));\ntest('空', () => assert.equal(total([]), 0));\ntest('文字の数', () => assert.equal(total([{ price: 100, qty: '3' }]), 300));\n",
                 "package.json": '{"name":"cart","scripts":{"test":"node --test"}}\n'}}


def run(name, task, minutes, effort=None):
    out = ROOT / "results/harness" / name / task
    work = out / "work" / "app"
    work.mkdir(parents=True, exist_ok=False)
    for f, s in FILES.get(task, {}).items():
        (work / f).write_text(s, encoding="utf-8", newline="\n")
    real = hub.settings

    def settings(mode=None):
        cfg, conf = real(mode)
        box = {**conf["sandbox"], "sandbox_home": str(out / "home"), "keep_home": str(out / "keep"), "downloads_dir": str(out / "downloads")}
        return cfg, {**conf, **({"reasoning_effort": effort} if effort else {}), "home_dir": str(out / "local"), "sandbox": box}
    hub.settings = settings
    try:
        cfg = settings()[0]
        urllib.request.urlopen(cfg.base_url + "/health", timeout=5).read()
        s = hub.Hub(io.StringIO()).session({"cwd": str(work), "sandbox": True, "lazy": True})
    finally:
        hub.settings = real
    c = s["command"]
    args = ["-i" if a == "-it" else a for a in c["args"]] + ["-p", TASKS[task][0], "--output-format", "stream-json", "--verbose"]
    t0 = time.time()
    with open(out / "log.jsonl", "wb") as log, open(out / "err.txt", "wb") as err:
        p = subprocess.Popen([c["file"], *args], stdin=subprocess.DEVNULL, stdout=log, stderr=err)
        try:
            p.wait(minutes * 60)
            end = "終わり"
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "stop", "-t", "2", c["box"]], capture_output=True)      # 自分で始めたものだけ
            p.wait(30)
            end = "時間切れ"
    calls, last = [], ""
    for line in open(out / "log.jsonl", encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        for b in (r.get("message") or {}).get("content") or [] if r.get("type") == "assistant" else []:
            if b.get("type") == "tool_use":
                calls.append(b["name"])
            if b.get("type") == "text":
                last = b["text"]
    res = {"task": task, "prompt": TASKS[task][0], "rubric": TASKS[task][1], "end": end, "seconds": round(time.time() - t0), "calls": len(calls), "answer": last}
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{task}: {end} {res['seconds']}秒 道具{len(calls)}回", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = argparse.ArgumentParser()
    a.add_argument("name")
    a.add_argument("tasks", nargs="+", choices=TASKS)
    a.add_argument("--minutes", type=float, default=10)
    a.add_argument("--effort", choices=["low", "medium", "high"], help="考える深さ。省くと config.toml のまま")
    a = a.parse_args()
    for t in a.tasks:
        run(a.name, t, a.minutes, a.effort)
