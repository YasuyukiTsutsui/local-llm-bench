"""同じモデルファイル(GSQ-RCO-IQ3_S)で、llama.cpp と Strata の出力の速さを、先読みの有無ごとに比べる。
1巡ごとにサーバーを起動し直し、構成の順番も巡ごとにずらす。結果は results/engine-speed/cmp-*.json。

  python bench/engine_compare.py [--reps 3] [--only strata-none ...]
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
GGUF = "F:/llm/strata/models/models/glimmer/Muse-Glimmer-1.5-30B-GSQ-RCO-IQ3_S.gguf"
ROOT = Path("F:/llm/strata/data/terminal/current")
BASE = Path(os.environ["LOCALAPPDATA"]) / "Strata/launch/gsq-rco-iq3_s-64k.json"   # strata launch が書いた起動設定
WORK = Path("F:/llm/strata/bench")
PORT = 8092
CONFIGS = {   # Strata は (下書きモデル DFlash-2, パターン予測)
    "llama-none": [], "llama-pattern": ["--extra=--spec-type", "--extra=ngram-mod"],
    "strata-none": (False, 0), "strata-pattern": (False, 1), "strata-default": (True, 1),
}


def strata(name, draft, suffix, gguf=None, ctx=65536):
    conf = json.loads(BASE.read_text(encoding="utf-8"))
    a = conf["args"]
    for key in ("--suffix", *([] if draft else ["--draft"])):
        if key in a:
            i = a.index(key)
            del a[i:i + 2]
    a += ["--suffix", str(suffix)]
    a[a.index("--ctx") + 1] = str(ctx)
    if gguf:      # strata launch が断るファイルを、エンジンに直接渡す
        a[a.index("--model") + 1] = str(Path(gguf))
    if not draft:
        conf.pop("glimmer_draft", None)
    log = WORK / f"{name}.engine.log"
    log.unlink(missing_ok=True)
    conf.update(args=a, log=str(log), port=PORT)
    for k in ("args_written", "args_derived", "user_args", "launch_set"):   # user_args は args より後から上書きする
        conf.pop(k, None)
    path = WORK / f"{name}.json"
    path.write_text(json.dumps(conf), encoding="utf-8")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "STRATA_DATA_DIR": "F:\\llm\\strata\\data"}
    out = (WORK / f"{name}.server.log").open("wb")
    p = subprocess.Popen([str(ROOT / "python/python.exe"), "-m", "serve.server", "--engine", "strata", "--config", str(path), "--host", "127.0.0.1",
                          "--port", str(PORT), "--parallel", "1"], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    for _ in range(240):
        if p.poll() is not None:
            raise RuntimeError(f"Strata が終了: {WORK / (name + '.server.log')}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/v1/models", timeout=2) as r:
                if json.load(r)["data"][0].get("status", {}).get("value", "loaded") == "loaded":
                    break
        except OSError:
            pass
        time.sleep(0.5)
    else:
        raise TimeoutError(name)
    ready = [l for l in log.read_text(encoding="utf-8", errors="replace").splitlines() if "ready: arch" in l][-1]
    if f"draft={int(draft)}" not in ready or f"suffix={suffix}" not in ready:   # 切ったつもりで動いていた、を防ぐ
        stop(p)
        raise RuntimeError(f"設定が効いていません: {ready}")
    return p


def stop(p):
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)   # 自分で起動したものだけ
    p.wait()
    time.sleep(2)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--reps", type=int, default=3)
    a.add_argument("--first", type=int, default=0)
    a.add_argument("--only", nargs="*", default=list(CONFIGS))
    a = a.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    for rep in range(a.first, a.first + a.reps):
        k = rep % len(a.only)
        for name in a.only[k:] + a.only[:k]:
            cmd = [sys.executable, "-X", "utf8", str(HERE / "engine_speed.py"), "--tag", f"cmp-{name}", "--reps", "1", "--first", str(rep), "--ctx", "65536", "--no-image"]
            print(f"== {rep} {name}", flush=True)
            p = None
            try:
                if name.startswith("llama"):
                    cmd += ["--gguf", GGUF, *CONFIGS[name]]
                else:
                    p = strata(name, *CONFIGS[name])
                    cmd += ["--url", f"http://127.0.0.1:{PORT}", "--name", "glimmer-gsq-rco-iq3_s"]
                out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=240)
                print(out.stdout.split("\n[")[0] if out.returncode == 0 else out.stderr[-600:], flush=True)
            except Exception as e:
                print("失敗", type(e).__name__, e, flush=True)
            finally:
                if p:
                    stop(p)


if __name__ == "__main__":
    main()
