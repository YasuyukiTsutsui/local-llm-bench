"""「任せられる」に届かなかった分野だけ、考える深さを high → xhigh と上げて解き直す。届いたらそこで打ち切る。

  python bench/escalate.py [--until 18:00]
落ちた課題だけを選び直すと偶然で良く見えるので、同じ分野・難しさの課題は全部やり直す。結果は深さごとに分ける。
まとめは results/effort.html。無人実行(away.py)が動いていれば、終わるのを待つ。
"""
import argparse
import html
import json
import socket
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from report import CSS, LEVEL, verdict  # noqa: E402
from tasks_other import TASKS  # noqa: E402

MODELS = ["unsloth-iq3m", "chips-iq3m"]
STEPS = [("medium", "work-bench"), ("high", "work-bench-high-v2"), ("xhigh", "work-bench-xhigh-v2")]
# 2026-12-22 に採点か指示の誤りを直した課題。直す前の結果は使わず、測り直した記録(V2)に置き換える。
# add-jobs: 安全に保存する正しい書き方の一部が不合格になっていた / fix-daily: 「最初の1件」が2通りに読めた / write-mail: 「40分」の語を必須にしていた
CHANGED, V2, V2_ROUNDS = {"add-jobs", "fix-daily", "write-mail"}, "work-bench-v2", 3


def cells(run):
    last = {}
    for name in (run, V2) if run == "work-bench" else (run,):
        f = ROOT / "results" / name / "results.jsonl"
        for l in f.read_text(encoding="utf-8").splitlines() if f.exists() else ():
            r = json.loads(l)
            if not r.get("error") and not (name == "work-bench" and r["task"] in CHANGED):
                last[r["model"], r["task"], r["round"]] = r
    out = defaultdict(list)
    for r in last.values():
        out[r["model"], r["cat"], r["level"]].append(r)
    return out


def write():
    data = [cells(run) for _, run in STEPS]
    h = [f"<!doctype html><html lang=ja><meta charset=utf-8><title>考える深さの比較</title><style>{CSS}</style><h1>考える深さを上げると使えるか</h1>",
         "<p>任せられる水準に届いたら、それより深い設定は試していない。回数が少ないので、小さな差は偶然の範囲。</p><table><tr><th>モデル</th><th>分野</th><th>難しさ</th>",
         "".join(f"<th>{e}</th>" for e, _ in STEPS), "</tr>"]
    for k in sorted({k for d in data for k in d}):
        h.append(f"<tr><td>{html.escape(k[0])}</td><td>{html.escape(k[1])}</td><td>{LEVEL[k[2]]}</td>")
        for d in data:
            c, t = verdict(d[k]) if d.get(k) else ("na", "未実施")
            h.append(f"<td class='{c}'>{t}</td>")
        h.append("</tr>")
    (ROOT / "results" / "effort.html").write_text("".join(h) + "</table></html>", encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--until", default="18:00")
    a = p.parse_args()
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 8098))
    except OSError:
        sys.exit("すでに動いています")
    log = ROOT / "results" / "away" / "escalate.log"
    log.parent.mkdir(parents=True, exist_ok=True)

    def say(t):
        print(t, flush=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%m-%d %H:%M:%S}] {t}\n")

    say("無人実行の終わりを待ちます")
    while True:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", 8097))
                break
            except OSError:
                pass
        time.sleep(20)
    say(f"直した課題を medium で測り直します: {', '.join(sorted(CHANGED))}")
    subprocess.run([sys.executable, "-X", "utf8", "-u", str(HERE / "run.py"), "--run", V2, "--effort", "medium", "--rounds", str(V2_ROUNDS),
                    "--until", a.until, "--only", *sorted(CHANGED)], cwd=ROOT)
    write()
    for (_, before), (effort, run) in zip(STEPS, STEPS[1:]):
        # 「まだ無理」を先に、その次に「確認すれば使える」を試す
        for want in ("no", "mid"):
            for m in MODELS:
                weak = {(c, l) for (mm, c, l), rs in cells(before).items() if mm == m and verdict(rs)[0] == want}
                ids = [t["id"] for t in TASKS if (t["cat"], t["level"]) in weak]
                if not ids or datetime.now().strftime("%H:%M") >= a.until:
                    continue
                say(f"{effort} / {m}: {', '.join(ids)}")
                subprocess.run([sys.executable, "-X", "utf8", "-u", str(HERE / "run.py"), "--run", run, "--effort", effort,
                                "--models", m, "--until", a.until, "--only", *ids], cwd=ROOT)
                write()
    write()
    say("全部終わりました。results/effort.html を開いてください")


if __name__ == "__main__":
    main()
