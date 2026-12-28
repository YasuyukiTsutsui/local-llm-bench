"""ハーネスの設定や使い方を、同じ課題を何度も解かせて比べる。1つずつ動かし、止めても同じコマンドで続きから動く。

  F:/llm/whisper/venv/Scripts/python.exe bench/harness_bench.py run --arms base,effort-med --tasks a,b --reps 1-5
  … report [--arms …] [--reps …]      合格率・点・時間の表
  … compare --arms 基準,比べる1,…     合格率の差、p 値、時間の比。環境が違えば、何が違うかも出す
  … selfcheck                         模範解答が合格し、元のままでは不合格になるか
新しい仕組みを 2026-12-28 の結果と比べる手順は docs/harness-compare.md。設定名の後ろに「@名前」を付けると、同じ設定を別の組として測れる。
止めるとき: bench/STOP を作る。利用者がローカルのタブを使い始めたら、その回を捨ててモデルを降ろし、使い終わるまで待つ。
モデルは専用の窓口(8095)で自分が起動したものだけを使い、config.toml と local_mode/ は変えない。
"""
import argparse
import contextlib
import ctypes
import hashlib
import http.client
import http.server
import io
import json
import math
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "local_mode"), str(ROOT / "scripts")]      # sandbox は local_mode のもの。bench/sandbox.py と取り違えない
import hub  # noqa: E402
import sandbox as tab  # noqa: E402  local_mode/sandbox.py(bench/sandbox.py ではない)
from agent import prepare  # noqa: E402
from netguard import NetGuard  # noqa: E402

TASKS, OUT, STOP = HERE / "harness_tasks", ROOT / "results/harness-bench", HERE / "STOP"
RUNS = Path("F:/llm/harness-bench")        # 作業フォルダと設定。数が多いので F: に置く
SPARE = Path("F:/llm/harness-bench/backup")                                  # 記録と道具の控え(C: とは別のディスク)
SPARE_RUNS = Path(os.environ["LOCALAPPDATA"]) / "harness-bench-backup/runs"   # 作業フォルダの控え(F: とは別のディスク)
PORT, ENGINE, LOCK = 8095, 8094, 8098      # 会話 → 8095(種を付ける中継)→ 8094(Strata)
DEADLINE = datetime.max                    # --until で決める。過ぎたら新しい回を始めない
MINUTES = 15                               # 1回の会話の上限。超えたら不合格
VRAM_OTHER = 850                           # ほかのアプリの VRAM(MiB)。超えると約110→10 token/s に落ちる(docs/speed-settings.md)
SLOW = 25                                  # 平均がこれ(token/s)を下回った回は、道具の不調として測り直す
RAM_LOW, RAM_OK = 4.0, 9.0                  # 空いている RAM(GB)。下回ったら、回の合間にモデルを降ろし、戻るまで待つ
COMMIT_LOW, COMMIT_OK = 3.0, 19.0           # Windows がまだ約束できるメモリ(GB)。載せている間の下限と、載せる前に要る量
QUIET_MIN = 16                             # 利用者のタブがこの分数静かなら、計測に戻る
TAB_HOMES = [Path("F:/llm") / d for d in ("claude-sandbox", "claude-sandbox-basalt", "claude-local")]
IMAGE = {"py": ("python:3.12-slim", "python", "test.py", 40), "js": ("node:24-slim", "node", "test.mjs", 40), "app": ("local-llm-sandbox:2.1.357", "node", "test.cjs", 120)}

# 調整に使う10課題と、段階4まで使わない6課題。分け方は docs/harness-research.md
TUNE = "app-extend cli-py sync-js app-puzzle report-py time-rules refactor app-budget long-file-py data-audit".split()
FINAL = "app-kanban long-file-js parser undo-js multi-js multi-py".split()
# 段階4のあとに新しく作った10課題のうち、pilot 3回で選んだ6課題。3回とも合格した n-diff-js n-long-js n-long-py n-stock-py は外した
FRESH = "n-cache-py n-ledger-py n-migrate-js n-query-py n-schedule-js n-template-js".split()
# 次に比べるときの決まった18課題。base と med-out16 の記録が全部にある(2026-12-28)
STANDARD = [*TUNE, "long-file-js", "undo-js", *FRESH]
REFERENCE = OUT / "reference-2026-12-28.json"      # 今回の結果と環境をまとめた基準。作り直さない

# 1つの会話で続けて頼む組。回ごとに順番を1つずらす
CHAINS = {"chain-a": "long-file-py report-py sync-js app-extend time-rules".split(), "chain-b": "data-audit cli-py refactor app-puzzle app-budget".split()}

# 検証したときの「今の設定」。2026-12-28 に config.toml を med-out16 と同じ値に変えたので、base の意味が変わらないように固定する
BEFORE = {"reasoning_effort": "low", "max_output": 8000, "compact_at": 35000}

MED = {"conf": {"reasoning_effort": "medium"}, "box": {"app_effort": "medium"}}

# 比べる設定。conf は [local_mode] の上書き、box は [local_mode.sandbox] の上書き、hooks は残すフック、flow は進め方
class Arms(dict):
    """「med-out16@次の名前」は med-out16 と同じ設定。記録だけを分ける。"""
    def __missing__(self, name):
        head, at, _ = name.partition("@")
        if not at:
            raise KeyError(name)
        return self[head]


ARMS = Arms({
    "base": {},
    "now": {"live": True},      # いまの config.toml と local_mode/ をそのまま使う。変えるたびに now@名前 で測る
    "pilot": {},      # 課題選びのための試し。比べるのには使わない
    "base2": {},      # 同じ設定の2組目。ぶれを測る
    "effort-med": {"conf": {"reasoning_effort": "medium"}, "box": {"app_effort": "medium"}},
    "effort-high": {"conf": {"reasoning_effort": "high"}, "box": {"app_effort": "high"}},
    # high は考える途中で上限(8,000 の4分の3)に当たり、何も書かずに終わることがあった。上限を広げ、その分だけ要約を早めた形
    "high-out16": {"conf": {"reasoning_effort": "high", "max_output": 16000, "compact_at": 30000}, "box": {"app_effort": "high"}},
    "med-out16": {"conf": {"reasoning_effort": "medium", "max_output": 16000, "compact_at": 30000}, "box": {"app_effort": "medium"}},
    # 長い会話。1課題では文脈が 35,000 に届かず要約が起きないので、5課題を続けて頼んで比べる
    "chain": {"chain": True},
    "chain-28": {"chain": True, "conf": {"compact_at": 28000}},
    "chain-41": {"chain": True, "conf": {"compact_at": 41000}},
    "no-gate": {"hooks": ["UserPromptSubmit", "PreToolUse"]},      # 終わる前の検査なし
    "no-recipe": {"hooks": ["PreToolUse", "Stop"]},                # 手順書なし
    "selftest": {"flow": "selftest"},      # 決まりを確かめるテストを、自分で書いて動かすよう頼む
    "review": {"flow": "review"},          # 新しい会話で見直させる
    "split": {"flow": "split"},            # 計画と実装を別の会話に分ける
    "retry-fix": {"flow": "retry_fix"},        # 不合格なら、落ちた項目を見せて同じ会話で直す(最大2回)
    "retry-fresh": {"flow": "retry_fresh"},    # 不合格なら、最初から解き直す(最大2回)
    # medium を土台に、工夫を1つずつ足す
    "med-selftest": {**MED, "flow": "selftest"},
    "med-review": {**MED, "flow": "review"},
    "med-checklist": {**MED, "flow": "checklist"},      # 決まりを先に書き出し、終わる前に1つずつ照らし合わせる
    "med-pick3": {**MED, "flow": "pick3"},              # 別々に3回解き、4つ目の会話が確かめて選ぶ。隠しテストの合否は使わない
    "med-nudge": {**MED, "flow": "nudge"},              # 終わったのにファイルが1つも変わっていなければ、同じ会話で書き込むよう頼む(最大2回)
    "med-short": {**MED, "short": True},                # 使い方の説明(CLAUDE.md)を、基本の4行だけにする
    "med-no-recipe": {**MED, "hooks": ["PreToolUse", "Stop"]},
    "med-no-gate": {**MED, "hooks": ["UserPromptSubmit", "PreToolUse"]},
    # 本体の比較。3つとも、シェルなし・フックなしでそろえる
    "cc-bare": {"hooks": [], "hide": ["Bash"]},
    "pi-bare": {"flow": "pi"},
    "oc-bare": {"flow": "opencode"},
})


def say(t):
    line = f"[{datetime.now():%m-%d %H:%M:%S}] {t}"
    print(line, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "progress.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def spare(everything=False):
    """別のディスクに控えを取る。元が控えより小さい(消えた、切れた)ときは、控えを上書きしない。"""
    (SPARE / "results").mkdir(parents=True, exist_ok=True)
    for f in [*OUT.glob("*.*"), RUNS / "server.log"]:      # 考える上限に当たった回数は、server.log から数える
        to = SPARE / "results" / f.name
        if f.is_file() and (not to.exists() or f.stat().st_size >= to.stat().st_size):
            shutil.copyfile(f, to.with_suffix(".new"))
            to.with_suffix(".new").replace(to)
    if everything:      # 道具・課題・文書は日時ごとに残す。作業フォルダは、増えた分だけ写す(元が消えても控えは消さない)
        to = SPARE / f"tools-{datetime.now():%m%d-%H%M%S}"
        shutil.copytree(TASKS, to / "bench/harness_tasks", dirs_exist_ok=True)
        for f in ("bench/harness_bench.py", "config.toml", *(str(x.relative_to(ROOT)) for x in (ROOT / "docs").glob("harness-*.md"))):
            (to / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / f, to / f)
        shutil.copytree(ROOT / "local_mode", to / "local_mode", ignore=shutil.ignore_patterns("__pycache__", "node_modules"), dirs_exist_ok=True)
        shutil.copytree(OUT / "same-seed", SPARE / "results/same-seed", dirs_exist_ok=True)
        subprocess.run(["robocopy", str(RUNS / "runs"), str(SPARE_RUNS), "/E", "/XO", "/XJ", "/R:1", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP"], capture_output=True)


def rows():
    p = OUT / "results.jsonl"
    return [json.loads(s) for s in p.read_text(encoding="utf-8").splitlines() if s.strip()] if p.exists() else []


# ---- 測った環境 ----

def digest(paths, root):
    h = hashlib.sha256()
    for f in sorted(x for p in paths for x in ([p] if p.is_file() else p.rglob("*")) if x.is_file() and not {"__pycache__", "node_modules"} & set(x.parts)):
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:16]


def environment():
    """結果を左右するもの。前の結果と比べるとき、どこが違うかを出すために残す。"""
    cfg, conf = REAL("strata")
    m, box, lm = cfg.model(conf["model"]), conf["sandbox"], ROOT / "local_mode"
    ask = lambda *c: subprocess.run(c, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).stdout.strip()
    size = lambda f: f"{Path(f).name} {Path(f).stat().st_size}"
    return {"モデル": size(m.path), "下書き": size(conf["draft"]), "エンジン": Path(conf["root"]).resolve().name + " / " + Path(conf["exe"]).parent.name,
            "温度など": {k: m.settings[k] for k in ("temperature", "top_p", "top_k")}, "文脈": [conf["ctx"], conf.get("kv")],
            "Claude Code": [box["image"], ask("docker", "image", "inspect", box["image"], "--format", "{{.Id}}")],
            "使わせない道具": conf.get("hide_tools", []), "タブの環境変数": conf.get("env", {}), "箱": {k: box.get(k) for k in ("memory", "cpus", "harness", "app_effort")},
            "手順書と検査": digest([lm / "harness"], lm), "タブの本体": digest([lm / "hub.py", lm / "sandbox.py", lm / "sandbox", *lm.glob("*.md")], lm),
            "GPU": ask("nvidia-smi", "-i", "0", "--query-gpu=name,driver_version", "--format=csv,noheader")}


def chosen(arm):
    """その設定で実際に効く値と、設定の中身。結果の1行ごとに残す。"""
    conf = settings_for(arm)()[1]
    return {**{k: conf[k] for k in BEFORE}, "arm": dict(ARMS[arm])}


def task_marks():
    return {d.name: digest([d], d) for d in sorted(TASKS.iterdir()) if (d / "task.json").exists()}


def stamp(env):
    """環境を envs.json に残し、短い名前を返す。結果の1行ごとに、この名前を付ける。"""
    env = {**env, "課題": task_marks()}
    name = hashlib.sha256(json.dumps(env, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:10]
    known = envs()
    if name not in known:
        (OUT / "envs.json").write_text(json.dumps({**known, name: env}, ensure_ascii=False, indent=1), encoding="utf-8")
    return name


def envs():
    f = OUT / "envs.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def env_of(r):
    """env のない行は、基準(2026-12-28)の環境で測ったもの。"""
    return r.get("env") or json.loads(REFERENCE.read_text(encoding="utf-8"))["env"]


def differs(a, b, ids):
    out = [f"{k}: {a.get(k)} → {b.get(k)}" for k in dict.fromkeys([*a, *b]) if k != "課題" and a.get(k) != b.get(k)]
    changed = [i for i in sorted(ids) if a["課題"].get(i) != b["課題"].get(i)]
    return out + (["課題の中身: " + "、".join(changed)] if changed else [])


# ---- 採点 ----

def grade(t, work):
    """隠しテストを、ネットのない使い捨てのコンテナで動かす。(全部合格か, 合った数, 全部の数, 出力)"""
    image, exe, name, limit = IMAGE[t["lang"]]
    box = "harness-grade-" + uuid.uuid4().hex[:10]
    test = (TASKS / t["id"] / name).resolve()
    args = ["docker", "run", "--rm", "--name", box, "--network", "none", "--memory", "1g", "--cpus", "2", "--pids-limit", "512", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--pull", "never", "--entrypoint", exe, "-v", f"{Path(work).resolve()}:/w:ro", "-v", f"{test}:/t/{name}:ro",
            *(["--tmpfs", "/tmp:size=256m", "-u", "node", "-e", "HOME=/tmp"] if t["lang"] == "app" else ["--read-only", "--tmpfs", "/tmp:size=64m", "-u", "1000:1000"]), "-w", "/tmp", image, *(["-B"] if exe == "python" else []), f"/t/{name}"]
    try:
        r = subprocess.run(args, capture_output=True, timeout=limit)
        out, code = (r.stdout + r.stderr).decode("utf-8", "replace"), r.returncode
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", box], capture_output=True)
        out, code = f"{limit}秒で終わらなかった", 1
    if code == 125:
        raise RuntimeError("Docker: " + out[-300:])      # 道具の失敗を、モデルの不合格にしない
    ok, ng = len(re.findall(r"^CHECK ok ", out, re.M)), len(re.findall(r"^CHECK ng ", out, re.M))
    return code == 0 and ng == 0 and ok > 0 and "ALL_OK" in out.splitlines()[-1:], ok, max(ok + ng, t["checks"]), out


def tasks(names=None):
    out = []
    for d in sorted(TASKS.iterdir()):
        if (d / "task.json").exists() and (not names or d.name in names):
            t = json.loads((d / "task.json").read_text(encoding="utf-8"))
            t.setdefault("checks", 0)
            out.append({**t, "prompt": (d / "prompt.md").read_text(encoding="utf-8").strip()})
    if names and len(out) != len(set(names)):
        sys.exit(f"ない課題があります: {set(names) - {t['id'] for t in out}}")
    return out


def lay(t, work, solved=False):
    work.mkdir(parents=True, exist_ok=False)
    shutil.copytree(TASKS / t["id"] / "start", work, dirs_exist_ok=True)
    if solved:
        shutil.copytree(TASKS / t["id"] / "solution", work, dirs_exist_ok=True)


def selfcheck(names):
    import tempfile
    bad = 0

    def one(t):
        with tempfile.TemporaryDirectory(prefix="harness-") as d:
            got = []
            for solved in (True, False):
                w = Path(d) / str(solved)
                lay(t, w, solved)
                got.append(grade(t, w))
            return t, got
    with ThreadPoolExecutor(3) as ex:
        for t, (a, b) in ex.map(one, tasks(names)):
            fine = a[0] and not b[0] and a[1] == a[2]
            bad += not fine
            print(f"{'ok' if fine else 'NG'} {t['id']:16} 模範 {a[1]}/{a[2]}  元のまま {b[1]}/{b[2]}")
            if not a[0]:
                print(a[3][-600:])
    return bad


# ---- モデル ----

def settings_for(arm, home=None):
    """本番の設定に、窓口と置き場と、比べたい所だけを重ねる。"""
    real = ARMS[arm]

    def settings(mode=None):
        cfg, conf = REAL("strata")
        cfg.server["port"] = PORT
        cfg.base_url = f"http://{cfg.server['host']}:{PORT}"
        box = {**conf["sandbox"], **real.get("box", {})}
        if home:
            box.update(sandbox_home=str(home / "home"), keep_home=str(home / "keep"), downloads_dir=str(home / "downloads"))
            conf = {**conf, "home_dir": str(home / "local")}
        conf = {**conf, "hide_tools": [*conf.get("hide_tools", []), *real.get("hide", [])]}
        return cfg, {**conf, **({} if real.get("live") else BEFORE), **real.get("conf", {}), "idle_minutes": 60, "work_dir": str(RUNS / "strata"), "sandbox": box}
    return settings


REAL, REAL_HOOKS = hub.settings, tab.hooks


class Relay(http.server.BaseHTTPRequestHandler):
    """問い合わせごとに違う乱数の種を付けて Strata に渡す。Strata は種がないと毎回同じ種を使い、同じ依頼には同じ答えを返すため。"""
    protocol_version = "HTTP/1.1"
    name, count = "", 0      # 種のもと(設定/課題/回)と、その中での何回目か

    def log_message(self, *a):
        pass

    def pass_on(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.command == "POST" and re.search(r"/(messages|completions|responses)(\?|$)", self.path):
            d = json.loads(body)
            Relay.count += 1
            d["seed"] = int.from_bytes(hashlib.sha256(f"{Relay.name}/{Relay.count}".encode()).digest()[:6], "big") + 1
            body = json.dumps(d, ensure_ascii=False).encode()
        self.close_connection = True
        up = http.client.HTTPConnection("127.0.0.1", ENGINE, timeout=900)
        try:
            up.request(self.command, self.path, body or None, {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection", "transfer-encoding", "accept-encoding")})
            got = up.getresponse()
            self.send_response(got.status)
            for k, v in got.getheaders():
                if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            while part := got.read1(65536):
                self.wfile.write(part)
                self.wfile.flush()
        except (OSError, http.client.HTTPException):
            pass      # どちらかが切った。もう片方も切って、モデルを止める
        finally:
            up.close()

    do_GET = do_POST = pass_on


class Server:
    proc = None

    def up(self):
        cfg, conf = settings_for("base")()
        cfg.server["port"], cfg.base_url = ENGINE, f"http://{cfg.server['host']}:{ENGINE}"
        if self.proc and self.proc.poll() is None:
            with contextlib.suppress(OSError):
                urllib.request.urlopen(cfg.base_url + "/v1/models", timeout=10).read()
                return
            self.down()
        why = hub.blocked({**conf, "vram_max": VRAM_OTHER})
        while why:
            say("待つ: " + why)
            for _ in range(30):
                time.sleep(10)
                if STOP.exists() or datetime.now() > DEADLINE:
                    raise KeyboardInterrupt
            why = hub.blocked({**conf, "vram_max": VRAM_OTHER})
        m = cfg.model(conf["model"])
        m.settings.update({k: conf[k] for k in ("ctx", "reasoning_effort", "mmproj_gpu")})
        cmd, extra = hub.strata_command(cfg, m, conf)
        self.proc = subprocess.Popen(cmd, **extra, stdin=subprocess.DEVNULL, stdout=open(RUNS / "server.log", "ab"), stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        t0 = time.time()
        while time.time() - t0 < 300:
            if self.proc.poll() is not None:
                raise RuntimeError(f"Strata が起動しない(code {self.proc.returncode})。{RUNS / 'server.log'}")
            with contextlib.suppress(OSError, ValueError, KeyError, IndexError):
                d = json.load(urllib.request.urlopen(cfg.base_url + "/v1/models", timeout=3))["data"][0]
                if d.get("status", {}).get("value", "loaded") == "loaded":
                    say(f"Strata を起動({time.time() - t0:.0f}秒、VRAM {hub.vram_used()} MiB)")
                    return
            time.sleep(1)
        raise RuntimeError("Strata の準備が終わらない")

    def down(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
            p.wait()


def ram_free():
    """空いている RAM と、Windows がまだ約束できるメモリ(RAM+ページファイル)。GB。モデルを載せると後者が16 GB 減る。"""
    m = (ctypes.c_ulonglong * 8)()
    ctypes.cast(m, ctypes.POINTER(ctypes.c_ulong))[0] = 64
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m[2] / 2**30, m[4] / 2**30


def wait_ram(server):
    ram, commit = ram_free()
    if ram >= RAM_LOW and commit >= (COMMIT_LOW if server.proc else COMMIT_OK):
        return
    say(f"PC のメモリの残りが少ないので(RAM {ram:.1f} GB、予約 {commit:.1f} GB)、モデルを降ろして待ちます")
    server.down()
    while ram_free()[0] < RAM_OK or ram_free()[1] < COMMIT_OK:
        time.sleep(20)
        if STOP.exists() or datetime.now() > DEADLINE:
            raise KeyboardInterrupt
    say("メモリが戻ったので、続けます")


class Busy(Exception):
    """利用者がローカルのタブを使い始めた。"""


def tab_time():
    """利用者のタブの会話が最後に動いた時刻。"""
    last = 0
    for h in TAB_HOMES:
        for f in h.glob("*/projects/*/*.jsonl") if h.name != "claude-local" else h.glob("projects/*/*.jsonl"):
            with contextlib.suppress(OSError):
                last = max(last, f.stat().st_mtime)
    return last


# ---- 1回の会話 ----

def talk(arm, home, work, prompt, log, resume=None, minutes=MINUTES):
    """本番のタブと同じコンテナと引数で、画面なしで1回頼む。"""
    want = ARMS[arm].get("hooks")
    hub.settings = settings_for(arm, home)
    tab.hooks = (lambda: {k: v for k, v in REAL_HOOKS().items() if k in want}) if want is not None else REAL_HOOKS
    seen = tab_time()
    try:
        c = hub.Hub(io.StringIO()).session({"cwd": str(work), "sandbox": True, "lazy": not resume, "resume": resume})["command"]
    finally:
        hub.settings, tab.hooks = REAL, REAL_HOOKS
    if ARMS[arm].get("short"):
        for f in (home / "home").glob("*/CLAUDE.md"):
            f.write_text((ROOT / "local_mode/guide.md").read_text(encoding="utf-8"), encoding="utf-8")
    args = ["-i" if a == "-it" else a for a in c["args"]] + ["-p", prompt, "--output-format", "stream-json", "--verbose"]
    t0, end = time.time(), "終わり"
    with open(log, "wb") as f, open(log.with_suffix(".err"), "wb") as err:
        p = subprocess.Popen([c["file"], *args], stdin=subprocess.DEVNULL, stdout=f, stderr=err, creationflags=subprocess.CREATE_NO_WINDOW)
        while p.poll() is None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(5)
            busy = tab_time() > seen
            if p.poll() is None and (busy or time.time() - t0 > minutes * 60):
                subprocess.run(["docker", "stop", "-t", "2", c["box"]], capture_output=True)      # 自分で始めたものだけ
                p.wait(60)
                if busy:
                    raise Busy
                end = "時間切れ"
    return {**read_log(log), "end": end, "sec": round(time.time() - t0, 1), "code": p.returncode}


def read_log(log):
    r = {"ctx": 0, "calls": 0, "turns": 0, "out": 0, "in": 0, "compact": 0, "cut": 0, "blocks": 0, "bash": 0, "session": None, "answer": "", "error": None}
    seen = set()
    for line in open(log, encoding="utf-8", errors="replace"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        r["session"] = d.get("session_id") or r["session"]
        if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
            r["compact"] += 1
        m = d.get("message") or {}
        if d.get("type") == "assistant":
            u = m.get("usage") or {}
            r["ctx"] = max(r["ctx"], sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")))      # 文脈の最大
            if m.get("stop_reason") == "max_tokens" and m.get("id") not in seen:
                r["cut"] += 1
                seen.add(m.get("id"))
            for b in m.get("content") or []:
                if b.get("type") == "tool_use":
                    r["calls"] += 1
                    r["bash"] += b["name"] == "Bash"
                elif b.get("type") == "text":
                    r["answer"] = b["text"][-600:]
        if d.get("type") == "user" and "hook feedback" in json.dumps(m.get("content"), ensure_ascii=False)[:200].lower():
            r["blocks"] += 1
        if d.get("type") == "result":
            u = d.get("usage") or {}
            r.update(turns=d.get("num_turns", 0), out=u.get("output_tokens", 0), **{"in": u.get("cache_read_input_tokens", 0) + u.get("input_tokens", 0)})
            r["error"] = d.get("subtype") if d.get("is_error") else None
            r["finished"] = True
    return r


def speed(since):
    """since 以降にエンジンが書いた文字の速さ(token/s)。"""
    with open(RUNS / "server.log", "rb") as f:
        f.seek(since)
        got = [(int(a), float(b)) for a, b in re.findall(rb"done: (\d+) tokens in [\d.]+ s \(([\d.]+) tok/s\)", f.read())]
    sec = sum(n / v for n, v in got if v)
    return round(sum(n for n, _ in got) / sec, 1) if sec else None


def solve(arm, t, rep):
    """1課題を1回。戻り値はそのまま記録する。"""
    base = RUNS / "runs" / arm / t["id"] / str(rep)
    if base.exists():      # 途中で切れた回。やり直す
        shutil.rmtree(base)
    work = base / "app"
    lay(t, work)
    flow, mark = FLOWS[ARMS[arm].get("flow", "one_shot")], (RUNS / "server.log").stat().st_size
    Relay.name, Relay.count = f"{arm}/{t['id']}/{rep}", 0
    r = flow(arm, t, base, work)
    r["asks"] = Relay.count
    r["tps"] = speed(mark)
    if r["tps"] and r["tps"] < SLOW:
        raise RuntimeError(f"遅すぎる({r['tps']} token/s、VRAM {hub.vram_used()} MiB)")
    check_tool(r)
    ok, n, of, out = grade(t, r.pop("work", work))
    (base / "grade.txt").write_text(out, encoding="utf-8")
    return {"arm": arm, "task": t["id"], "rep": rep, "ok": ok, "score": round(n / of, 3) if of else 0, "checks": f"{n}/{of}", **r, "at": f"{datetime.now():%Y-%m-%dT%H:%M:%S}"}


def solve_chain(arm, which, rep):
    """5課題を1つの会話で続けて頼む。課題ごとにフォルダを分け、1つ終わるたびに採点する。"""
    base = RUNS / "runs" / arm / which / str(rep)
    if base.exists():
        shutil.rmtree(base)
    names, out, session = CHAINS[which], [], None
    names = names[(rep - 1) % 5:] + names[:(rep - 1) % 5]
    todo = {t["id"]: t for t in tasks(names)}
    for n in names:
        lay(todo[n], base / "app" / n)
    for i, n in enumerate(names, 1):
        Relay.name, Relay.count, mark = f"{arm}/{which}/{rep}/{n}", 0, (RUNS / "server.log").stat().st_size
        r = talk(arm, base, base / "app", f"次の依頼です。作業するフォルダは ./{n} です。ほかのフォルダは変えないでください。\n\n{todo[n]['prompt']}", base / f"log{i}.jsonl", resume=session)
        check_tool(r)
        session, r["asks"], r["tps"] = r["session"], Relay.count, speed(mark)
        if r["tps"] and r["tps"] < SLOW:
            raise RuntimeError(f"遅すぎる({r['tps']} token/s、VRAM {hub.vram_used()} MiB)")
        ok, k, of, text = grade(todo[n], base / "app" / n)
        (base / f"grade{i}.txt").write_text(text, encoding="utf-8")
        out.append({"arm": arm, "task": n, "rep": rep, "ok": ok, "score": round(k / of, 3), "checks": f"{k}/{of}", **r, "chain": which, "place": i, "at": f"{datetime.now():%Y-%m-%dT%H:%M:%S}"})
    return out


def check_tool(r):
    """モデルの出来ではなく、道具の失敗で終わった回を見分ける。"""
    if not r.get("finished") and r["end"] == "終わり":
        raise RuntimeError(f"結果を出さずに終わった(code {r['code']}) {r.get('error') or ''}")
    if r.get("error") and "max_turns" not in r["error"]:
        raise RuntimeError(f"{r['error']}: {r['answer'][:200]}")


def one_shot(arm, t, base, work):
    return talk(arm, base, work, t["prompt"], base / "log1.jsonl")


SUMS = ("calls", "turns", "out", "in", "compact", "cut", "blocks", "bash", "sec")


def join(parts):
    """何回かの会話を1回分の記録にまとめる。時間と量は合計、終わり方は最後のもの。"""
    return {**parts[-1], **{k: round(sum(p[k] for p in parts), 1) for k in SUMS}, "talks": len(parts),
            "error": next((p["error"] for p in parts if p["error"]), None), "finished": all(p.get("finished") for p in parts),
            "end": next((p["end"] for p in parts if p["end"] != "終わり"), "終わり")}


def selftest(arm, t, base, work):
    return talk(arm, base, work, t["prompt"] + "\n\n終わる前に、書かれている決まりを1つずつ確かめるテストを /tmp に書いて動かし、落ちたら直してください。", base / "log1.jsonl")


def checklist(arm, t, base, work):
    return talk(arm, base, work, t["prompt"] + "\n\n先に、守るべき決まりを1つずつ /tmp/checklist.md に書き出してください。終わる前にそれを読み直し、1つずつ、できたものと照らし合わせてください。", base / "log1.jsonl")


def pick3(arm, t, base, work):
    root, parts = base / "pick", []
    for n in (1, 2, 3):
        lay(t, root / f"try{n}")
        parts.append(talk(arm, base / f"home{n}", root / f"try{n}", t["prompt"], base / f"log{n}.jsonl"))
    ask = ("次の依頼を3人が別々に行った結果が、./try1 ./try2 ./try3 にあります。依頼の決まりを1つずつ確かめるテストを /tmp に書いて3つとも動かし、結果が食い違う所は、依頼の文に照らしてどれが正しいかを判断してください。"
           "いちばん良いものを選び、残った間違いを直して、フォルダの中身を ./final に置いてください(元のフォルダと同じ並びで)。\n\n--- 依頼 ---\n")
    parts.append(talk(arm, base, root, ask + t["prompt"], base / "log4.jsonl"))
    done = root / "final"
    return {**join(parts), "work": done if done.is_dir() else root / "try1", "picked": done.is_dir()}


def review(arm, t, base, work):
    a = talk(arm, base, work, t["prompt"], base / "log1.jsonl")
    ask = "次の依頼の作業が、このフォルダで一通り終わっています。依頼の決まりを1つずつ、今のファイルと実際の動きで確かめ、食い違いがあれば直してください。なければ変えなくてかまいません。\n\n--- 依頼 ---\n"
    return join([a, talk(arm, base, work, ask + t["prompt"], base / "log2.jsonl")])


def split(arm, t, base, work):
    ask = "次の依頼の計画だけを立ててください。関係するファイルを読み、直す場所、手順、間違えやすい決まり、確かめ方を PLAN.md に書いてください。ほかのファイルはまだ変えないでください。\n\n--- 依頼 ---\n"
    a = talk(arm, base, work, ask + t["prompt"], base / "log1.jsonl")
    b = talk(arm, base, work, t["prompt"] + "\n\n計画が PLAN.md にあります。読んでから、実装と確認まで終えてください。", base / "log2.jsonl")
    (work / "PLAN.md").unlink(missing_ok=True)
    return join([a, b])


def snap(work):
    return {str(f.relative_to(work)): hashlib.sha256(f.read_bytes()).hexdigest() for f in work.rglob("*") if f.is_file() and ".claude" not in f.relative_to(work).parts}


def nudge(arm, t, base, work):
    """考える途中で打ち切られ、何も書かずに「できました」と終わるのを防ぐ。隠しテストの合否は使わない。"""
    was = snap(work)
    parts = [talk(arm, base, work, t["prompt"], base / "log1.jsonl")]
    for n in (2, 3):
        if snap(work) != was:
            break
        parts.append(talk(arm, base, work, "フォルダの中のファイルが、まだ1つも変わっていません。考えた内容を、いまファイルに書き込んで、依頼を終わらせてください。", base / f"log{n}.jsonl", resume=parts[-1]["session"]))
    return {**join(parts), "nudged": len(parts) - 1, "still": snap(work) == was}


def retry_fix(arm, t, base, work):
    parts, ask = [talk(arm, base, work, t["prompt"], base / "log1.jsonl")], "確認したところ、次の項目が条件を満たしていませんでした。原因を調べて直してください。\n\n"
    for n in (2, 3):
        ok, _, _, out = grade(t, work)
        if ok:
            break
        bad = [x[9:] for x in out.splitlines() if x.startswith("CHECK ng ")]
        parts.append(talk(arm, base, work, ask + ("\n".join(bad) or out[-1200:])[:1500], base / f"log{n}.jsonl", resume=parts[-1]["session"]))
    return join(parts)


def retry_fresh(arm, t, base, work):
    parts = [talk(arm, base, work, t["prompt"], base / "log1.jsonl")]
    for n in (2, 3):
        if grade(t, work)[0]:
            break
        work = base / f"try{n}" / "app"
        lay(t, work)
        parts.append(talk(arm, base / f"try{n}", work, t["prompt"], base / f"log{n}.jsonl"))
    return {**join(parts), "work": work}


def other(name):
    """Pi か OpenCode。このPCの上で、シェルなし・外部通信なしで動かす。"""
    def flow(arm, t, base, work):
        cfg, conf = settings_for(arm)()
        cfg.raw["agents"]["home_dir"] = str(base / "home")
        m = cfg.model(conf["model"])
        log, seen = base / "log1.jsonl", tab_time()
        opt = SimpleNamespace(web=False, shell=False, ctx=conf["ctx"], prompt=[t["prompt"]])
        with NetGuard(base / "net.jsonl", allow_web=False) as guard:
            cmd, env = prepare(cfg, name, m, cfg.base_url, guard.url, opt)
            if name == "pi":
                f = base / "home/pi/agent/models.json"
                d = json.loads(f.read_text(encoding="utf-8"))
                for x in d["providers"]["local"]["models"]:
                    x["maxTokens"] = conf["max_output"]
                cmd[1:1] = ["--mode", "json"]
            else:
                f = base / "home/opencode/.config/opencode/opencode.json"
                d = json.loads(f.read_text(encoding="utf-8"))
                for x in d["providers"]["local"]["models"].values():
                    x["limit"]["output"] = conf["max_output"]
                d["permissions"].append({"action": "question", "resource": "*", "effect": "deny"})      # 無人なので質問させない
                cmd[2:2] = ["--format", "json"]
            f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            t0, end = time.time(), "終わり"
            with open(log, "wb") as out, open(log.with_suffix(".err"), "wb") as err:
                p = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, creationflags=subprocess.CREATE_NO_WINDOW)
                while p.poll() is None:
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        p.wait(3)
                    busy = tab_time() > seen
                    if p.poll() is None and (busy or time.time() - t0 > MINUTES * 60):
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)      # 自分で始めたものだけ
                        p.wait(60)
                        if busy:
                            raise Busy
                        end = "時間切れ"
        return {**read_other(log, name), "end": end, "sec": round(time.time() - t0, 1), "code": p.returncode, "finished": p.returncode == 0}
    return flow


def read_other(log, name):
    r = {k: 0 for k in SUMS} | {"session": None, "answer": "", "error": None}
    for line in open(log, encoding="utf-8", errors="replace"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        kind = d.get("type")
        if name == "pi":
            m = d.get("message") or {}
            r["calls"] += kind == "tool_execution_start"
            r["compact"] += kind in ("compaction_start", "auto_compaction_start")
            if kind == "message_end" and m.get("role") == "assistant":
                u = m.get("usage") or {}
                r["turns"] += 1
                r["out"] += u.get("output", 0)
                r["in"] += u.get("input", 0) + u.get("cacheRead", 0)
                r["cut"] += m.get("stopReason") == "length"
                r["error"] = m.get("errorMessage") if m.get("stopReason") == "error" else None
                r["answer"] = "".join(b.get("text", "") for b in m.get("content") or [] if b.get("type") == "text")[-600:]
        else:
            q = d.get("part") or {}
            r["calls"] += kind == "tool_use"
            if kind == "step_finish":
                k = q.get("tokens") or {}
                r["turns"] += 1
                r["out"] += k.get("output", 0) + k.get("reasoning", 0)
                r["in"] += k.get("input", 0) + (k.get("cache") or {}).get("read", 0)
                r["cut"] += q.get("reason") == "length"
            elif kind == "text":
                r["answer"] = q.get("text", "")[-600:]
            elif kind == "error":
                r["error"] = json.dumps(d.get("error"), ensure_ascii=False)[:300]
    return r


FLOWS = {"one_shot": one_shot, "selftest": selftest, "checklist": checklist, "pick3": pick3, "review": review, "split": split, "nudge": nudge, "retry_fix": retry_fix, "retry_fresh": retry_fresh, "pi": other("pi"), "opencode": other("opencode")}


# ---- 全体 ----

def wait_tab(server):
    server.down()
    say("利用者がローカルのタブを使い始めたので、モデルを降ろして待ちます")
    while time.time() - tab_time() < QUIET_MIN * 60:
        time.sleep(20)
        if STOP.exists() or datetime.now() > DEADLINE:
            raise KeyboardInterrupt
    say("タブが静かになったので、続けます")


def run(plan, names):
    """plan は [(設定の並び, 回の番号の並び), …]。前から順に、モデルを1回だけ載せて通す(載せ直す瞬間に PC のメモリが足りなくなるため)。"""
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK))
    except OSError:
        sys.exit("すでに動いています")
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "strata").mkdir(exist_ok=True)
    done = {(r["arm"], r["task"], r["rep"]) for r in rows()}
    todo = []
    for arms, reps in plan:
        part = [(a, t, n) for n in reps for t in tasks(names) for a in arms if not ARMS[a].get("chain") and (a, t["id"], n) not in done]      # 設定を交互に。時間帯の影響を片方に寄せない
        part += [(a, {"id": c}, n) for n in reps for c in CHAINS for a in arms if ARMS[a].get("chain") and (a, CHAINS[c][0], n) not in done]
        done |= {(a, t["id"], n) for a, t, n in part}
        todo += part
        say(f"予定: {','.join(arms)} {min(reps)}〜{max(reps)}回目 残り {len(part)}回")
    try:
        spare(everything=True)
    except (OSError, shutil.Error) as e:
        say(f"控えを取れなかった: {e}")
    env = stamp(environment())
    # 環境が変わったのに同じ名前で足すと、前の結果と混ざる
    sets = {a: chosen(a) for a, _, _ in todo}
    if mixed := sorted({r["arm"] for r in rows() if r["arm"] in sets and (env_of(r) != env or r.get("set", sets[r["arm"]]) != sets[r["arm"]])}):
        sys.exit(f"前の記録と環境か設定が違うので、同じ名前では足せません: {mixed}。{mixed[0].partition('@')[0]}@新しい名前 のように分けてください")
    server, wrong = Server(), 0
    relay = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Relay)
    relay.daemon_threads = True
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    try:
        for i, (a, t, n) in enumerate(todo, 1):
            while True:
                if STOP.exists() or datetime.now() > DEADLINE:
                    return say("止めました(STOP か打ち切りの時刻)")
                try:
                    wait_ram(server)
                    server.up()
                    got = solve_chain(a, t["id"], n) if ARMS[a].get("chain") else [solve(a, t, n)]
                    break
                except Busy:
                    wait_tab(server)
                except (RuntimeError, OSError, subprocess.SubprocessError) as e:      # 道具の失敗。モデルの不合格とは数えない
                    wrong += 1
                    say(f"道具の失敗 {wrong}: {a} {t['id']} {n}: {e}")
                    with (OUT / "faults.jsonl").open("a", encoding="utf-8") as f:
                        f.write(json.dumps({"arm": a, "task": t["id"], "rep": n, "error": str(e)[:500], "at": str(datetime.now())}, ensure_ascii=False) + "\n")
                    server.down()
                    if wrong >= 4:
                        raise
                    time.sleep(5)
            wrong = 0
            with (OUT / "results.jsonl").open("a", encoding="utf-8") as f:
                f.write("".join(json.dumps({**r, "env": env, "set": sets[r["arm"]]}, ensure_ascii=False) + "\n" for r in got))
                f.flush()
                os.fsync(f.fileno())      # 停電や強制終了で消えないよう、すぐディスクに書く
            with contextlib.suppress(OSError):
                spare()
            for r in got:
                say(f"{i}/{len(todo)} {a} {r['task']} {n}: {'合格' if r['ok'] else '不合格'} {r['checks']} {r['sec']:.0f}秒 道具{r['calls']} {r['tps']}tok/s 差し戻し{r['blocks']} 要約{r['compact']} メモリの残り{'%.0f/%.0f' % ram_free()}GB{' ' + r['end'] if r['end'] != '終わり' else ''}")
    except KeyboardInterrupt:
        say("止めました")
    finally:
        server.down()


def wilson(k, n, z=1.96):
    if not n:
        return 0, 0
    p = k / n
    c, h, d = p + z * z / 2 / n, z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n), 1 + z * z / n
    return (c - h) / d, (c + h) / d


def compare(a, b, names=None, reps=None, tries=20000):
    """b の合格率 − a の合格率、課題ごとに札を混ぜる並べ替え検定の p 値、時間の比。a と b は設定名を + でつないでまとめられる。"""
    pick = lambda s: [r for r in rows() if r["arm"] in s.split("+") and (not names or r["task"] in names) and (not reps or r["rep"] in reps)]
    x, y, rnd = pick(a), pick(b), random.Random(1)
    ids = {r["task"] for r in x} & {r["task"] for r in y}
    x, y = ([r for r in v if r["task"] in ids] for v in (x, y))
    group = [([r["ok"] for r in x if r["task"] == i], [r["ok"] for r in y if r["task"] == i]) for i in ids]
    gap = lambda g: sum(sum(q) / len(q) - sum(p) / len(p) for p, q in g) / len(g)      # 課題ごとの差の平均
    real, hit = gap(group), 0
    for _ in range(tries):
        mixed = []
        for p, q in group:
            v = p + q
            rnd.shuffle(v)
            mixed.append((v[:len(p)], v[len(p):]))
        hit += abs(gap(mixed)) >= abs(real) - 1e-9
    logs = lambda v: sum(sum(math.log(r["sec"]) for r in v if r["task"] == i) / sum(r["task"] == i for r in v) for i in ids) / len(ids)
    known, seen = envs(), [sorted({env_of(r) for r in v}) for v in (x, y)]
    odd = list(dict.fromkeys(d for p in seen[0] for q in seen[1] if p != q for d in differs(known[p], known[q], ids)))
    return {"差": real, "p": (hit + 1) / (tries + 1), "時間の比": math.exp(logs(y) - logs(x)), "回数": (len(x), len(y)), "課題": len(ids), "環境の違い": odd}


def thought_out():
    """考える上限に当たった回数を、サーバーの記録の時刻から回ごとに数える。{(設定, 課題, 回): 回数}"""
    hits, wait = [], False
    for line in open(RUNS / "server.log", encoding="utf-8", errors="replace"):
        wait = wait or "thinking budget reached" in line
        if wait and (m := re.search(r"done: .*, (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]", line)):
            hits.append(datetime.fromisoformat(m[1]).timestamp())
            wait = False
    out = {}
    for r in rows():
        end = datetime.fromisoformat(r["at"]).timestamp()
        out[r["arm"], r["task"], r["rep"]] = sum(end - r["sec"] - 12 <= h <= end for h in hits)      # 12秒は採点の分
    return out


def report(arms, names, reps):
    rs = [r for r in rows() if (not names or r["task"] in names) and (not reps or r["rep"] in reps)]
    arms = arms or list(dict.fromkeys(r["arm"] for r in rs))
    ids = list(dict.fromkeys(r["task"] for r in rs))
    over = thought_out()
    med = lambda v: sorted(v)[len(v) // 2] if v else 0
    print("設定            合格       95%の幅     点    中央秒 合計分 出力tok 道具 差戻 要約 切れ 考え切れた回 時間切れ")
    for a in arms:
        x = [r for r in rs if r["arm"] == a]
        if x:
            k, n = sum(r["ok"] for r in x), len(x)
            lo, hi = wilson(k, n)
            avg = lambda f: sum(r[f] for r in x) / n
            print(f"{a:14} {k:3}/{n:<3} {k / n:4.0%} {lo:4.0%}-{hi:4.0%} {avg('score'):5.2f} {med([r['sec'] for r in x]):6.0f} {sum(r['sec'] for r in x) / 60:6.0f} {avg('out'):7.0f} {avg('calls'):4.1f} {avg('blocks'):4.1f} {sum(r['compact'] for r in x):4} {sum(r['cut'] for r in x):4} {sum(over[r['arm'], r['task'], r['rep']] > 0 for r in x):6} {sum(r['end'] != '終わり' for r in x):4}")
    print("\n課題ごとの合格数 / 平均点")
    print(" " * 16 + " ".join(f"{a[:12]:>12}" for a in arms))
    for i in ids:
        cell = []
        for a in arms:
            x = [r for r in rs if r["arm"] == a and r["task"] == i]
            cell.append(f"{sum(r['ok'] for r in x)}/{len(x)} {sum(r['score'] for r in x) / len(x):.2f}" if x else "-")
        print(f"{i:16}" + " ".join(f"{c:>12}" for c in cell))


def span(s):
    out = []
    for p in s.split(","):
        a, _, b = p.partition("-")
        out += range(int(a), int(b or a) + 1)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("do", choices=["run", "report", "selfcheck", "compare"])
    p.add_argument("--arms")
    p.add_argument("--tasks")
    p.add_argument("--reps")
    p.add_argument("--plan", help="続けて測る組。例: \"1-2:base,effort-med;3-5:base\"")
    p.add_argument("--until", help="この時刻を過ぎたら新しい回を始めない。例: 2027-01-10T21:00")
    a = p.parse_args()
    DEADLINE = datetime.fromisoformat(a.until) if a.until else DEADLINE
    arms, names, reps = a.arms and a.arms.split(","), {"tune": TUNE, "final": FINAL, "fresh": FRESH, "standard": STANDARD}.get(a.tasks, a.tasks and a.tasks.split(",")), a.reps and span(a.reps)
    if arms and (bad := {x.partition("@")[0] for y in arms for x in y.split("+")} - set(ARMS)):
        sys.exit(f"ない設定: {bad}")
    plan = [(y.split(","), span(x)) for x, _, y in (q.strip().partition(":") for q in (a.plan or "").split(";") if q.strip())]
    if bad := {x.partition("@")[0] for y, _ in plan for x in y} - set(ARMS):
        sys.exit(f"ない設定: {bad}")
    if a.do == "selfcheck":
        sys.exit(1 if selfcheck(names) else 0)
    elif a.do == "compare":      # --arms 基準,比べる1,比べる2…(base+base2 のようにまとめられる)
        for b in arms[1:]:
            c = compare(arms[0], b, names, reps)
            print(f"{b:14} 対 {arms[0]}: 合格率の差 {c['差'] * 100:+5.1f}点  p={c['p']:.3f}  時間 {c['時間の比']:.2f}倍  回数 {c['回数']} 課題 {c['課題']}")
            for d in c["環境の違い"]:
                print(f"    環境が違う  {d[:300]}")
    elif a.do == "report":
        report(arms, names, reps)
    else:
        run(plan or [(arms or ["base"], reps or [1])], names)
