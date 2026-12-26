"""実物での確認。Strata と Basalt のタブを開いて載せ替え、コンテナの中の Claude Code に作業をさせる。約2分。GPU が空いていること。

  F:/llm/whisper/venv/Scripts/python.exe -X utf8 local_mode/test_swap.py [basalt のタブに頼むこと]
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
CODE = ("stats.py の median は偶数個のとき間違えます。直して、test_stats.py を python3 -m unittest で実行し、合格したことを確かめてください。"
        "次に shot.png を開いて何が写っているか教えてください。開けなければ、開けないと答えてください。")
hub = subprocess.Popen([sys.executable, "-X", "utf8", str(Path(__file__).with_name("hub.py"))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                       env={**os.environ, "LOCAL_MODE_NO_VRAM_CHECK": "1"})      # 開いているアプリを閉じずに試す
n = 0


def until(ok):
    for line in hub.stdout:
        m = json.loads(line)
        if m.get("event") == "state":
            print(f"    {time.time() - t0:5.1f}秒 {m.get('mode') or '既定'}: {m['llm']} {m.get('error') or ''}", flush=True)
        if ok(m):
            return m
    sys.exit("hub が終わってしまいました")


def ask(cmd, **kw):
    global n
    n += 1
    hub.stdin.write(json.dumps({"id": n, "cmd": cmd, **kw}) + "\n")
    hub.stdin.flush()
    return until(lambda m, i=n: m.get("id") == i)


def claude(ses, text):
    args = [a for a in ses["command"]["args"] if a != "-it"]
    t = time.time()
    r = subprocess.run(["docker", *args, "-p", text], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=280)
    print(f"  claude {time.time() - t:.1f}秒 code {r.returncode}\n{r.stdout.strip()}\n{r.stderr.strip()[-400:]}", flush=True)


t0 = time.time()
ok = True
with tempfile.TemporaryDirectory(prefix="llm-swap-") as d:
    p = Path(d).resolve() / "proj"
    p.mkdir()
    (p / "stats.py").write_text("def median(v):\n    s = sorted(v)\n    return s[len(s) // 2]\n", encoding="utf-8")
    (p / "test_stats.py").write_text("import unittest\nfrom stats import median\n\n\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(median([1, 2, 3, 4]), 2.5)\n        self.assertEqual(median([3, 1, 2]), 2)\n\n\n"
                                     "if __name__ == '__main__':\n    unittest.main()\n", encoding="utf-8")
    (p / "shot.png").write_bytes((Path(__file__).parent.parent / "images/check.png").read_bytes())
    try:
        for mode, text in ((None, "「はい」とだけ答えてください。"), ("basalt", sys.argv[1] if len(sys.argv) > 1 else CODE), (None, "「はい」とだけ答えてください。")):
            print(f"\n[{mode or '既定'}]", flush=True)
            ses = ask("session", cwd=str(p), sandbox=True, mode=mode)
            if not ses["ok"]:
                sys.exit(ses["error"])
            got = ask("wake", mode=mode)
            while got["ok"] and got["llm"] == "loading":
                got = {**until(lambda m: m.get("event") == "state" and m["llm"] != "loading"), "ok": True}
            ok &= got.get("llm") == "ready"
            claude(ses, text)
        r = subprocess.run([sys.executable, "test_stats.py"], cwd=p, capture_output=True, text=True)
        ok &= r.returncode == 0
        print("\n直したコードのテスト:", "合格" if r.returncode == 0 else r.stderr[-300:])
    finally:
        hub.stdin.close()
        print("hub の終了コード", hub.wait(40))
sys.exit(not ok)
