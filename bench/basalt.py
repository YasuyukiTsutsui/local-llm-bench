"""Basalt と、普段のタブと同じ Strata を、同じ問題で交互に測る。計画は docs/basalt-plan.md。続きから再開する。

  python bench/basalt.py safety | speed | short | long | tight | ten | ctx131 | tasks | report
"""
import contextlib
import json
import os
import random
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import psutil

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts")]
import cache_speed  # noqa: E402
import engine_speed  # noqa: E402
from agent import base_env  # noqa: E402
from check import VramPeak, vram_mib  # noqa: E402
from config import ROOT, Config  # noqa: E402
from netguard import NetGuard  # noqa: E402

HOME = Path("F:/llm/basalt")
APP = HOME / "basalt-v0.11.0-windows-x64"
PACK = HOME / "models/Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt"
OUT = ROOT / "results/basalt"
PORT, CTX, TIGHT = 8093, 49152, 1100
LONG = ["docs/local-mode.md", "docs/browser-plan.md", "docs/harness-usage.md", "docs/claude-local-plan.md", "local_mode/hub.py", "bench/run.py", "scripts/research.py",
        "scripts/delegate.py", "bench/hybrid.py", "bench/browser_tasks.py", "local_mode/sandbox.py", "docs/local-llm-harness.md", "bench/tasks_code.py"]
SHORT = [["docs/local-mode.md", "docs/browser-plan.md", "docs/harness-usage.md", "docs/claude-local-plan.md", "local_mode/hub.py", "bench/run.py", "scripts/research.py"],
         ["docs/word-analysis.md", "docs/stock-agent-plan.md", "docs/stock-backtest.md", "docs/word-analysis-plan.md", "docs/local-llm-harness.md", "local_mode/sandbox.py", "bench/hybrid.py", "bench/browser_tasks.py"]]


class Net:
    """プロセスと子の接続先を 0.2 秒ごとに見て、このPCの外あてを残す。"""
    def __init__(self, pid):
        self.pid, self.outside, self.listen, self.samples, self._stop = pid, set(), set(), 0, threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _loop(self):
        while not self._stop.wait(0.2):
            with contextlib.suppress(psutil.Error):
                root = psutil.Process(self.pid)
                for p in [root, *root.children(recursive=True)]:
                    with contextlib.suppress(psutil.Error):
                        for c in p.net_connections("inet"):
                            if c.status == "LISTEN":
                                self.listen.add(f"{c.laddr.ip}:{c.laddr.port}")
                            if c.raddr and not c.raddr.ip.startswith("127.") and c.raddr.ip != "::1":
                                self.outside.add(f"{p.name()} -> {c.raddr.ip}:{c.raddr.port}")
                self.samples += 1

    def close(self):
        self._stop.set()
        self._t.join()
        return {"samples": self.samples, "listen": sorted(self.listen), "outside": sorted(self.outside)}


def wait_free(limit=4000):
    """普段のタブなどが GPU を使っている間は、止めずに空くまで待つ。"""
    told = False
    while vram_mib() > limit:
        if not told:
            print(f"GPU が使用中({vram_mib()} MiB)。空くまで待つ", flush=True)
            told = True
        time.sleep(15)


@contextlib.contextmanager
def basalt(name, ctx=CTX, effort="low", vision=False, port=PORT, extra=()):
    """起動して (url, 起動秒数, 接続の記録) を渡す。"""
    env = base_env(HOME / "home", "http://127.0.0.1:9")
    log = OUT / f"{name}.server.log"
    with NetGuard(OUT / "proxy-blocked.jsonl") as guard, log.open("wb") as f:
        env.update({k: guard.url for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")}, PYTHONUTF8="1")
        cmd = [str(APP / "bin/basalt.exe"), "serve", str(PACK), "--alias", "basalt", "--host", "127.0.0.1", "--port", str(port), "--gpu", "0", "--kv", "int8",
               "--max-context", str(ctx), "--spec", "16", "--vram-reserve-mib", "256", "--reasoning-effort", effort,
               "--temperature", "1.0", "--top-p", "0.95", "--top-k", "64", "--min-p", "0"] + (["--vision", "dynamic"] if vision else []) + list(extra)   # 同じ引数は後ろが勝つ
        t0 = time.perf_counter()
        proc = subprocess.Popen(cmd, cwd=APP, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        net = Net(proc.pid)
        try:
            while True:
                if proc.poll() is not None or time.perf_counter() - t0 > 180:
                    raise RuntimeError("Basalt が起動しません: " + log.read_text("utf-8", "replace")[-700:])
                with contextlib.suppress(OSError, ValueError):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                        if json.load(r).get("loaded"):
                            break
                time.sleep(0.5)
            yield f"http://127.0.0.1:{port}", time.perf_counter() - t0, net
        finally:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)   # 自分で起動したものだけ
            proc.wait()
            rec = net.close()
            with (OUT / "network.jsonl").open("a", encoding="utf-8") as g:
                g.write(json.dumps({"name": name, "time": time.strftime("%F %T"), **rec}, ensure_ascii=False) + "\n")
            time.sleep(2)


@contextlib.contextmanager
def started(name, fails, **kw):
    """VRAM 不足で起動しなければ5回まで試す。失敗は fails に残す。"""
    while True:
        cm = basalt(name, **kw)
        try:
            got = cm.__enter__()
            break
        except RuntimeError as e:
            why = re.search(r"needs.*?available", str(e))
            if not why:
                raise
            fails.append(why[0])
            print("  起動に失敗:", why[0], flush=True)
            if len(fails) >= 5:
                raise RuntimeError(f"5回とも起動しない: {why[0]}") from None
    try:
        yield got
    finally:
        cm.__exit__(None, None, None)


@contextlib.contextmanager
def engine(kind, name, fails):
    cfg = Config()
    if kind == "basalt":
        with started(name, fails) as (url, load, _):
            yield url, load, cfg.model("chips-iq3m").settings
    else:
        m = cfg.model("chips-iq3m")
        m.settings.update(mmproj_gpu=False)
        cache_speed.OUT = OUT
        with cache_speed.strata(cfg, m, {}, name) as (url, load, _):
            yield url, load, m.settings


@contextlib.contextmanager
def ballast(target):
    """ほかのアプリの使用量が target MiB になるように VRAM を占有する。"""
    if not target:
        yield None
        return
    base = vram_mib()
    size, proc = max(1, target - base - 200), None      # 200 は CUDA が使う分の見込み。ずれは下で直す
    try:
        for _ in range(4):
            proc = subprocess.Popen([sys.executable, str(HERE / "vram_ballast.py"), str(size)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            proc.stdout.readline()
            time.sleep(1.5)
            now = vram_mib()
            if abs(now - target) <= 40:
                break
            if size == 1 and now > target:
                raise RuntimeError(f"計測の準備の失敗: ほかのアプリが {base} MiB で、{target} MiB の状態を作れない")
            size = max(1, size + target - now)
            proc.kill()
            proc.wait()
            time.sleep(1.5)
        else:
            raise RuntimeError(f"計測の準備の失敗: {target} MiB にそろわない({now} MiB)")
        yield now
    finally:
        if proc:
            proc.kill()
            proc.wait()
            time.sleep(1)


def ten(url, d, seed, chars=112000, files=LONG, timeout=None):
    """長い資料に散らした10個の番号を、名前と対で拾わせる。"""
    rnd = random.Random(seed)
    names = ["青い倉庫", "北の港", "古い時計", "赤い橋", "森の駅", "白い灯台", "南の市場", "石の門", "丘の図書館", "川の水車"]
    rnd.shuffle(names)
    want = {n: rnd.randrange(10000, 99999) for n in names}
    doc, step, parts = cache_speed.corpus(files, chars), chars // 10, []
    for i, n in enumerate(names):
        cut = i * step + rnd.randrange(step // 4, step * 3 // 4)
        parts += [doc[i * step:cut], f"\n\n【{n}の番号は {want[n]} です】\n\n", doc[cut:(i + 1) * step]]
    q = (f"資料番号 {seed}\n\n{''.join(parts)}\n\nこの資料には「【〇〇の番号は 12345 です】」の形の記載が10か所あります。全部拾い、"
         "名前をキー、番号を値(数)にした JSON オブジェクト1つだけを、コードブロックで答えてください。")
    r = cache_speed.ask(url, [{"role": "user", "content": q}], seed, d)
    try:
        got = json.loads(engine_speed.code_of(r["answer"]))
    except ValueError:
        got = {}
    r.update(step="番号10個", seed=seed, right=sum(str(got.get(n)) == str(v) for n, v in want.items()), wrong=sum(str(v) not in map(str, want.values()) for v in got.values()))
    r["ok"] = r["right"] == 10
    print(f"  番号10個: {r['right']}/10 入力 {r['prompt']} 最初 {r['ttft_s']:.1f}s {r['tps'] or 0:.1f} token/s", flush=True)
    return r


def docs(kind):
    return [cache_speed.corpus(LONG, 112000)] * 2 if kind != "short" else [cache_speed.corpus(f, 36000) for f in SHORT]


def stage(name, reps, target, work):
    """両エンジンを交互に、1回ごとに起動し直して測る。"""
    for rep in range(reps):
        for kind in ("strata", "basalt") if rep % 2 == 0 else ("basalt", "strata"):
            tag = f"{name}-{kind}-{rep}"
            path = OUT / f"{tag}.json"
            if path.exists():
                continue
            wait_free()
            rec = {"stage": name, "engine": kind, "rep": rep, "time": time.strftime("%F %T"), "vram_before": vram_mib(), "start_fails": [], "rows": []}
            print(f"[{tag}] 開始前の VRAM {rec['vram_before']} MiB", flush=True)
            with VramPeak() as v:
                try:
                    with ballast(target) as held:
                        rec["others"] = held
                        with engine(kind, tag, rec["start_fails"]) as (url, load, d):
                            rec["load_s"] = load
                            cache_speed.ask(url, [{"role": "user", "content": "こんにちは"}], 1, d)
                            work(url, d, rep, rec["rows"])
                except Exception as e:
                    rec["error"] = f"{type(e).__name__}: {e}"[:900]
                    print("  失敗:", rec["error"], flush=True)
            rec["vram_peak"] = v.peak
            path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")


def speed(url, d, rep, rows):
    rows += engine_speed.measure(url, "basalt" if str(PORT) in url else "chips-iq3m", 1, d, False, rep)


def safety():
    """起動・待機・応答中の接続先と、文章・コード・画像への答え。画像つきは 24K でしか起動しない。"""
    d = Config().model("chips-iq3m").settings
    for name, ctx, vision in (("safety-48k", CTX, False), ("safety-24k-image", 24576, True)):
        wait_free()
        fails = []
        with VramPeak() as v, started(name, fails, ctx=ctx, vision=vision) as (url, load, net):
            time.sleep(60)      # 待機中
            rows = engine_speed.measure(url, "basalt", 1, d, vision)
            time.sleep(15)
            rec = {"load_s": load, "start_fails": fails, "vram_peak": v.peak, "listen": sorted(net.listen), "outside": sorted(net.outside), "samples": net.samples, "rows": rows}
        (OUT / f"{name}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print(name, {k: x for k, x in rec.items() if k != "rows"}, [(r["case"], r["ok"]) for r in rows], flush=True)


def ctx131():
    files = LONG + SHORT[1] + ["bench/tasks_other.py", "bench/browser_site.py", "stock/words.py", "stock/backtest.py", "stock/words_run.py", "scripts/netcheck.py", "scripts/agent.py",
                               "scripts/test_delegate.py", "docs/speed-settings.md", "stock/read.py", "stock/words_priced.py", "local_mode/test_hub.py", "bench/cache_speed.py"]
    files = list(dict.fromkeys(files))
    wait_free()
    rec = {"stage": "ctx131", "engine": "basalt", "vram_before": vram_mib(), "start_fails": [], "rows": []}
    with VramPeak() as v:
        try:
            with started("ctx131", rec["start_fails"], ctx=131072) as (url, load, _):
                rec["load_s"] = load
                d = Config().model("chips-iq3m").settings
                for seed in (1, 2):
                    rec["rows"].append(ten(url, d, seed, 280000, files))
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"[:900]
            print(rec["error"])
    rec["vram_peak"] = v.peak
    (OUT / "ctx131.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")


def tasks():
    """25課題。run.py の仕組みのまま、サーバーだけ Basalt に替える。文脈は乗り換え後と同じ 48K。"""
    import run

    class Cfg(Config):
        def __init__(self):
            super().__init__()
            self.raw["models"]["basalt"] = dict(self.raw["models"]["unsloth-iq3m"])
            self.raw["agents"] = {**self.raw["agents"], "ctx": CTX}
            self.server["port"] = PORT
            self.base_url = f"http://127.0.0.1:{PORT}"

    @contextlib.contextmanager
    def running(cfg, m):
        wait_free()
        fails = []
        with started(f"tasks-{int(time.time())}", fails, effort=m.settings["reasoning_effort"], vision=bool(m.mmproj), ctx=24576 if m.mmproj else CTX) as (_, load, _n):
            yield load, None
    run.Config, run.running = Cfg, running
    sys.argv = ["run.py", "--run", "basalt/tasks", "--models", "basalt", "--rounds", "2", *sys.argv[2:]]
    run.main()


def report():
    data = {}
    for f in sorted(OUT.glob("*-*-[0-9].json")):
        j = json.loads(f.read_text(encoding="utf-8"))
        data.setdefault((j["stage"], j["engine"]), []).append(j)
    mid = lambda v, n=1: f"{statistics.median(v):.{n}f}({min(v):.{n}f}〜{max(v):.{n}f})" if v else "-"
    print("| 段階 | エンジン | 種類 | 回数 | 最初の文字まで(秒) | 出力 token/s | 正答 | 途中で失敗した回 | 開始前 VRAM | VRAM 最大 |\n" + "|" + "---|" * 10)
    for (s, e), js in data.items():
        rows = [r for j in js for r in j["rows"]]
        for case in dict.fromkeys(r.get("case") or r["step"] for r in rows) or ["-"]:
            g = [r for r in rows if (r.get("case") or r["step"]) == case]
            ok = f"{sum(r['right'] for r in g)}/{10 * len(g)}" if case == "番号10個" else f"{sum(r['ok'] for r in g)}/{len(g)}"
            print(f"| {s} | {e} | {case} | {len(g)} | {mid([r['ttft_s'] for r in g], 2)} | {mid([r['tps'] for r in g if r['tps']])} | {ok} | "
                  f"{sum('error' in j for j in js)}/{len(js)} | {min(j['vram_before'] for j in js)}〜{max(j['vram_before'] for j in js)} | {max(j['vram_peak'] for j in js):,} |")


STAGES = {
    "speed": lambda: stage("speed", 4, None, speed),
    "short": lambda: stage("short", 4, None, lambda u, d, r, rows: rows.extend(cache_speed.scenario(u, d, 200 + r, docs("short")))),
    "long": lambda: stage("long", 4, None, lambda u, d, r, rows: rows.extend(cache_speed.scenario(u, d, 300 + r, docs("long"), True))),
    "tight": lambda: stage("tight", 3, TIGHT, lambda u, d, r, rows: rows.extend(cache_speed.scenario(u, d, 400 + r, docs("long"), True))),
    "ten": lambda: stage("ten", 3, None, lambda u, d, r, rows: rows.append(ten(u, d, 500 + r))),
    "safety": safety, "ctx131": ctx131, "tasks": tasks, "report": report}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    STAGES[sys.argv[1]]()
