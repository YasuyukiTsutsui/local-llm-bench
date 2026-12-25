"""実物での通し確認。音声ファイルを渡すと、聞き取りと整形の結果と時間を出す。

  F:/llm/whisper/venv/Scripts/python.exe local_mode/test_live.py 声1.webm 声2.wav [--claude "頼みごと" --dir 作業フォルダ]
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
p = argparse.ArgumentParser()
p.add_argument("audio", nargs="*")
p.add_argument("--claude")
p.add_argument("--dir", default=".")
opt = p.parse_args()
hub = subprocess.Popen([sys.executable, str(Path(__file__).with_name("hub.py"))], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                       text=True, encoding="utf-8")
events = []


def ask(cmd, **kw):
    hub.stdin.write(json.dumps({"id": cmd, "cmd": cmd, **kw}) + "\n")
    hub.stdin.flush()
    return until(lambda m: m.get("id") == cmd)


def until(ok):
    for line in hub.stdout:
        m = json.loads(line)
        events.append(m)
        if ok(m):
            return m
    sys.exit("hub が終わってしまいました")


t = time.time()
ses = ask("session")
print("session", {k: v for k, v in ses.items() if k != "env"}, f"{time.time() - t:.1f}秒")
if ses["ok"] and ses["llm"] != "ready" and not any(e.get("llm") == "ready" and "event" in e for e in events):
    print(until(lambda m: m.get("event") == "state" and m["llm"] != "loading"), f"{time.time() - t:.1f}秒")
if opt.claude:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC", "CLAUDE"))} | ses["env"]
    t = time.time()
    r = subprocess.run(["claude", "-p", opt.claude, "--permission-mode", "acceptEdits"], cwd=opt.dir, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    print("claude", f"{time.time() - t:.1f}秒", r.stdout.strip(), r.stderr.strip()[-300:])
for f in opt.audio:
    m = ask("transcribe", audio=base64.b64encode(Path(f).read_bytes()).decode())
    print(f"\n[{Path(f).name}] 聞き取り {m.get('hear_sec')}秒 / 整形 {m.get('polish_sec')}秒 {m.get('note') or m.get('error') or ''}\n  元: {m.get('raw')}\n  後: {m.get('text')}")
hub.stdin.close()
print("\nhub の終了コード", hub.wait(30))
