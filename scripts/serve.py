"""設定ファイルで選んだモデルで llama-server を起動する。Ctrl+C で止まる。"""
import contextlib
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from config import ROOT, Config, parser
from osdep import llama_server


def command(cfg, m):
    s = m.settings
    cmd = [str(llama_server(cfg.llama_dir)), "-m", str(m.path), "--alias", m.name,
           "--host", cfg.server["host"], "--port", str(cfg.server["port"]),
           "-c", str(s["ctx"]), "-ngl", str(s["gpu_layers"]), "--parallel", str(s.get("parallel", 1)),
           # 同時に解くときは、質問の控えをメモリに持たない(既定では最大8GB。32GB の PC では足りなくなる)
           *(["--cache-ram", "0"] if s.get("parallel", 1) > 1 else []),
           "--temp", str(s["temperature"]), "--top-p", str(s["top_p"]),
           "--top-k", str(s["top_k"]), "--min-p", str(s["min_p"]),
           "--reasoning-effort", s["reasoning_effort"],
           "--offline",                      # llama-server 自身に外部通信をさせない
           "--cors-origins", "localhost"]    # 既定の * だと、閲覧中のサイトからモデルを呼べてしまう
    if m.mmproj:
        cmd += ["--mmproj", str(m.mmproj)]
        if not s["mmproj_gpu"]:
            cmd.append("--no-mmproj-offload")
    return cmd + [str(a) for a in s["extra_args"]]


def preflight(cfg, m):
    if not llama_server(cfg.llama_dir).exists():
        sys.exit("llama.cpp がありません。先に python scripts/install_llama.py を実行してください。")
    if any(not p.exists() for _, _, p in m.files):
        sys.exit(f"モデルがありません。先に python scripts/download.py --model {m.name} を実行してください。")
    with socket.socket() as sock:
        if sock.connect_ex((cfg.server["host"], cfg.server["port"])) == 0:
            sys.exit(f"ポート {cfg.server['port']} は使用中です。起動中のサーバーを止めるか、port を変えてください。")


@contextlib.contextmanager
def running(cfg, m):
    """サーバーを起動し、準備ができたら (起動秒数, ログのパス) を渡す。抜けるときに止める。"""
    preflight(cfg, m)
    log = ROOT / "results" / f"server-{m.name}.log"
    with log.open("wb") as f:
        t0 = time.perf_counter()
        proc = subprocess.Popen(command(cfg, m), stdout=f, stderr=subprocess.STDOUT)
        try:
            while True:
                if proc.poll() is not None:
                    raise RuntimeError(f"llama-server が終了しました(code {proc.returncode})。ログ: {log}")
                if time.perf_counter() - t0 > cfg.server["startup_timeout"]:
                    raise TimeoutError(f"起動が時間内に終わりません。ログ: {log}")
                try:
                    with urllib.request.urlopen(cfg.base_url + "/health", timeout=2) as r:
                        if json.load(r).get("status") == "ok":
                            break
                except (urllib.error.URLError, OSError):
                    pass
                time.sleep(0.5)
            yield time.perf_counter() - t0, log
        finally:
            proc.terminate()
            proc.wait()


def main():
    args = parser(__doc__).parse_args()
    cfg = Config()
    m = cfg.model(args.model)
    preflight(cfg, m)
    print(f"モデル: {m.name}\nURL: {cfg.base_url}(ブラウザで開くとチャット画面)", flush=True)
    try:
        sys.exit(subprocess.run(command(cfg, m)).returncode)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
