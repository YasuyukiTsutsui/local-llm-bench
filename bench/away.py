"""外出中に全部を順番に動かす。Claude は使わない。止まっても、同じコマンドで続きから動く。

  python bench/away.py [--until 18:00]
順番: 動いている調査を待つ → 足りないトレンド調査 → ハーネスの動作確認 → 画像処理の GPU 試験 → 25課題の検証
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "scripts")]
from config import Config  # noqa: E402

OUT = ROOT / "results" / "away"
MODELS = ["unsloth-iq3m", "chips-iq3m"]


def say(t):
    line = f"[{datetime.now():%m-%d %H:%M:%S}] {t}"
    print(line, flush=True)
    with (OUT / "progress.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def step(name, cmd, minutes):
    """済んだ段階は飛ばす。失敗しても次へ進む。"""
    mark = OUT / f"{name}.done"
    if mark.exists():
        return
    say(f"開始: {name}")
    with (OUT / f"{name}.log").open("ab") as f:
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-u", *cmd], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            code = p.wait(timeout=minutes * 60)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
            code = "時間切れ"
    say(f"終了: {name} → {'成功' if code == 0 else f'失敗({code})。{name}.log を参照'}")
    if code == 0:
        mark.write_text(datetime.now().isoformat(), encoding="utf-8")
    time.sleep(5)


def port_busy():
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", Config().server["port"])) == 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--until", default="18:00", help="この時刻を過ぎたら新しい課題を始めない")
    a = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    lock = socket.socket()   # 二重に動かさない
    try:
        lock.bind(("127.0.0.1", 8097))
    except OSError:
        sys.exit("すでに動いています")
    (OUT / "pid.txt").write_text(str(os.getpid()), encoding="utf-8")
    say("開始。先に動いている調査があれば、終わるまで待ちます")
    quiet = 0
    while quiet < 6:   # モデルの入れ替えの合間を「終わった」と見誤らないよう、60秒続けて空きなら進む
        quiet = 0 if port_busy() else quiet + 1
        time.sleep(10)
    run = "x-trends-20261222"
    for m in MODELS:
        if not (ROOT / "results" / run / f"{m}.json").exists():
            work = Path(Config().raw["research"]["work_dir"]) / run / m
            if work.exists():   # 途中で切れた調査は消さずに名前を変え、最初からやり直す
                work.rename(work.with_name(f"{m}-interrupted-{int(time.time())}"))
            step(f"research-{m}", ["scripts/research.py", "--model", m, "--run", run], 110)
    step("harness-live", ["bench/live_check.py"], 40)
    step("mmproj-gpu", ["bench/mmproj_gpu.py"], 30)
    now = datetime.now()
    h, mi = map(int, a.until.split(":"))
    left = (now.replace(hour=h, minute=mi) - now).total_seconds() / 60
    if left > 0:
        step("work-bench", ["bench/run.py", "--until", a.until], left + 40)
    if (ROOT / "results/work-bench/results.jsonl").exists():
        rows = [json.loads(l) for l in (ROOT / "results/work-bench/results.jsonl").read_text(encoding="utf-8").splitlines()]
        say(f"検証の記録 {len(rows)}件(全部で {25 * 3 * len(MODELS)}件)")
    say("全部終わりました。results/work-bench/summary.html を開いてください")


if __name__ == "__main__":
    main()
