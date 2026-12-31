"""ローカル LLM モードの本体。モデルの起動、音声の文字起こし、文章の整形をまとめて受け持つ。

Claude Terminal が子プロセスとして起動し、標準入出力で1行1件の JSON をやり取りする。
通信の窓口を開かないので、よそのサイトからは呼べない。アプリが閉じると標準入力も閉じ、モデルごと終了する。

  受け取る: {"id": 1, "cmd": "session"}
  返す:     {"id": 1, "ok": true, ...}   途中の知らせは {"event": "state", "llm": "ready", ...}

命令は session / wake / status / transcribe / browser / browser_type / stop。設定は config.toml の [local_mode]。
session と wake の mode は、タブが使うエンジン("basalt" など)。なければ config.toml の engine。
VRAM に2つは載らないので、違うエンジンのタブを使い始めると、動いているほうを止めて載せ替える。
"""
import base64
import contextlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
import ear_kanaria  # noqa: E402
import sandbox  # noqa: E402
from agent import base_env  # noqa: E402
from config import Config  # noqa: E402
from serve import command  # noqa: E402

LOG = ROOT / "results" / "local-mode-server.log"


ENGINES = ("strata", "llama", "basalt")


def settings(mode=None):
    """毎回読み直す。config.toml を書き換えたら、次の操作から効く。"""
    cfg = Config()
    conf = cfg.raw["local_mode"]
    engine = mode or conf.get("engine", "llama")
    if engine not in ENGINES or (mode and mode not in conf):
        raise ValueError(f"config.toml に [local_mode.{engine}] がありません")
    # [local_mode.strata] のような表は、そのエンジンを選んだときだけ上書きとして効く
    conf = {**conf, **conf.get(engine, {}), "engine": engine}
    if conf.get("port"):      # エンジンごとに窓口を分け、止まったタブに別のモデルが答えないようにする
        cfg.server["port"] = conf["port"]
        cfg.base_url = f"http://{cfg.server['host']}:{conf['port']}"
    return cfg, conf


# Claude Code は「文脈 - 最大出力 - この予備」を超えると会話を要約する(2.1.357 で実測)。予備は設定では減らせない
COMPACT_RESERVE = 13000


def claude_window(conf):
    """Claude Code に伝える文脈の大きさ。compact_at で要約が始まるように、予備の分を足して伝える。
    本当の上限を超えそうな出力はサーバー側が短くし、入力が超えたら Claude Code が要約してやり直す。"""
    if not conf.get("compact_at"):
        return conf["ctx"]
    return min(conf["compact_at"], conf["ctx"] - 4000) + conf["max_output"] + COMPACT_RESERVE


# ---- 用語と整形 ----

def words(text=None):
    """words.txt を [(正しい書き方, [聞き間違い...])] にする。"""
    if text is None:
        text = (HERE / "words.txt").read_text(encoding="utf-8")
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            right, _, wrong = line.partition("=")
            out.append((right.strip(), [w.strip() for w in wrong.split(",") if w.strip()]))
    return out


def accept(raw, new):
    """整形の結果を使ってよいか。長さが大きく変わったら、答えたり省いたりした疑いがあるので使わない。"""
    new = re.sub(r"</?(音声|用語)>", "", new or "").strip()
    a, b = (len(re.sub(r"[\s、。,.!?！？]", "", s)) for s in (raw, new))
    # 口ぐせを除くと短くなるのは普通。話していない数字が出たら使わない。数字が減ってよいのは言い直しのときだけ。
    # 「三枚」と「3枚」は同じ数と見なす。漢字1文字の数は「一緒」のような言葉にも入るので、数える言葉が続くときだけ見張る
    was, now = ear_kanaria.runs(raw), ear_kanaria.runs(new)
    value, arabic = ear_kanaria.value, lambda s: re.search(r"\d", s)
    said, wrote = {value(s) for s, _ in was}, {value(s) for s, _ in now}
    added = {value(s) for s, _ in now if arabic(s) or len(s) > 1} - said
    lost = {value(s) for s, counted in was if arabic(s) or (counted and s != "一")} - wrote
    fixed = re.search(r"やっぱ|じゃな|ではな|違[うえいっ]|間違|訂正|いや", raw)
    if not b or b > a * 1.3 + 12 or b < a * 0.45 - 4 or added or (lost and not fixed):
        return None
    return new


# ---- モデル ----

def strata_command(cfg, m, conf):
    """Strata の起動のしかた。strata launch は非検閲版を断るので、同梱のサーバーに設定を直接渡す。"""
    root, work = Path(conf["root"]), Path(conf["work_dir"])
    missing = [str(p) for p in (root / "python/python.exe", Path(conf["exe"]), Path(conf["draft"]), Path(conf["tokenizer"])) if not p.exists()]
    if missing:
        raise RuntimeError("Strata のファイルがありません: " + ", ".join(missing))
    run = {"exe": conf["exe"], "cwd": str(root), "arch": "muse-glimmer", "family": "glimmer", "model_name": m.name, "tokenizer": conf["tokenizer"],
           "args": ["--model", str(m.path), "--ctx", str(conf["ctx"]), "--parallel", "1", "--kv", conf.get("kv", "auto"), "--draft", conf["draft"], "--suffix", "1"],
           "glimmer_draft": conf["draft"], "drafting": "off", "mtp": False, "gpu": 0, "lib_dirs": [], "log": str(work / "engine.log"),
           "sampling": {k: m.settings[k] for k in ("temperature", "top_p", "top_k")}, "reasoning_effort": conf["reasoning_effort"]}
    work.mkdir(parents=True, exist_ok=True)
    path = work / "local-mode.json"
    path.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
    cmd = [str(root / "python/python.exe"), "-m", "serve.server", "--engine", "strata", "--config", str(path),
           "--host", cfg.server["host"], "--port", str(cfg.server["port"]), "--parallel", "1", "--any-model",
           "--offline", "--idle-unload", str(conf["idle_minutes"] * 60)]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "STRATA_DATA_DIR": str(work)}
    return cmd, {"cwd": root, "env": env}


def basalt_command(cfg, conf):
    """Basalt の起動のしかた。鍵などの環境変数は渡さず、外への通信は行き止まりの中継先に向ける。"""
    app, pack, home = Path(conf["root"]), Path(conf["pack"]), Path(conf["work_dir"])
    exe = app / "bin/basalt.exe"
    missing = [str(p) for p in (exe, app / ".venv/Scripts/python.exe", pack) if not p.exists()]
    if missing:
        raise RuntimeError("Basalt のファイルがありません: " + ", ".join(missing))
    d = cfg.raw["defaults"]
    cmd = [str(exe), "serve", str(pack), "--alias", conf["model"], "--host", cfg.server["host"], "--port", str(cfg.server["port"]), "--gpu", "0",
           "--kv", conf["kv"], "--max-context", str(conf["ctx"]), "--spec", "16", "--vram-reserve-mib", str(conf["vram_reserve"]),
           "--reasoning-effort", conf["reasoning_effort"], "--temperature", str(d["temperature"]), "--top-p", str(d["top_p"]), "--top-k", str(d["top_k"]),
           "--idle-unload", str(conf["idle_minutes"] * 60)]
    return cmd, {"cwd": app, "env": {**base_env(home, "http://127.0.0.1:9"), "PYTHONUTF8": "1"}}


def run_quiet(cmd):
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def vram_used():
    return int(run_quiet(["nvidia-smi", "-i", "0", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]))


# アプリ別の使用量。nvidia-smi は Windows では答えられないので、タスクマネージャーと同じ数字を読む
PER_APP = r"""[Console]::OutputEncoding = [Text.Encoding]::UTF8
(Get-Counter '\GPU Process Memory(*)\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | ForEach-Object {
  if ($_.InstanceName -match 'pid_(\d+)_') { "$([math]::Round($_.CookedValue / 1MB))`t$((Get-Process -Id $matches[1] -ErrorAction SilentlyContinue).ProcessName)" } }"""
# 閉じられないもの: Windows の画面の部品、このタブのアプリ、サンドボックスに要る Docker
NOT_CLOSABLE = {"", "dwm", "csrss", "explorer", "searchhost", "shellhost", "shellexperiencehost", "startmenuexperiencehost", "textinputhost",
                "applicationframehost", "lockapp", "claude terminal", "docker desktop"}
WATCH_STEP = 5     # 秒。載せたモデルが休んでいないかを見る間隔
WAIT_STEP = 2      # 秒。空くのを待つ間、調べ直す間隔


def apps_using(text, used, least, ignore=()):
    """[(アプリ名, MiB)] を多い順に。ありえない大きさの数字が混ざることがあるので、全体の使用量を超えるものは捨てる。"""
    sums, skip = {}, NOT_CLOSABLE | {x.lower() for x in ignore}
    for line in text.splitlines():
        mib, _, name = line.partition("\t")
        name = name.strip()
        if mib.isdigit() and int(mib) <= used and name.lower() not in skip:
            sums[name] = sums.get(name, 0) + int(mib)
    return [(k, v) for k, v in sorted(sums.items(), key=lambda x: -x[1]) if v >= least]


def blocked(conf):
    """モデルを載せる前に、ほかのアプリの VRAM を見る。始めてよければ None、まだなら閉じるよう頼む文。

    vram_max は合計の上限、vram_app_max はアプリごとの上限(Basalt だけ。使っているアプリを全部閉じてもらう)。
    """
    limit, each = conf.get("vram_max"), conf.get("vram_app_max")
    if not limit or os.environ.get("LOCAL_MODE_NO_VRAM_CHECK"):
        return None
    try:
        for _ in range(8):      # 止めたばかりのモデルの分は、空くまで少しかかる
            used = vram_used()
            if used <= limit:
                break
            time.sleep(0.25)
        if used <= limit and not each:
            return None
        apps = apps_using(run_quiet(["powershell", "-NoProfile", "-NonInteractive", "-Command", PER_APP]), used, each or 50, conf.get("vram_ignore", []))
    except (OSError, ValueError, subprocess.SubprocessError) as e:      # 調べられなくても、モデルは使えるようにする
        print("vram:", e, file=sys.stderr, flush=True)
        return None
    if used <= limit and not apps:
        return None
    names = "、".join(f"{k} {v}" for k, v in apps[:5]) + (f" ほか{len(apps) - 5}個" if len(apps) > 5 else "")
    if each and apps:
        return f"GPU を使うアプリを全部閉じてください: {names}(MiB)。閉じると自動で始めます"
    return f"GPU を使うアプリを閉じてください: 合計 {used:,} MiB を {limit:,} 以下に" + (f"({names})" if apps else "") + "。空くと自動で始めます"


class Llm:
    """モデルのサーバーを1つだけ持つ。使わない時間が続くと、サーバーが自分で VRAM を空ける。"""

    def __init__(self, tell):
        self.tell, self.proc, self.state, self.error = tell, None, "off", None
        self.mode, self.engine = None, None      # いま載せているのは、どのタブのエンジンか
        self.lock = threading.Lock()

    def set(self, state, error=None):
        self.state, self.error = state, error
        self.tell(event="state", llm=state, error=error, mode=self.mode)

    def live(self, cfg):
        """動いているモデルの名前。なければ None。"""
        try:
            with urllib.request.urlopen(cfg.base_url + "/v1/models", timeout=2) as r:
                m = json.load(r)["data"][0]
            if not self.proc or m.get("status", {}).get("value", "loaded") == "loaded":   # Strata は読み込み中でも一覧を返す
                return m["id"]
            return ""
        except urllib.error.HTTPError:
            return ""          # 読み込み中
        except (OSError, KeyError, IndexError, ValueError):
            return None

    def resting(self, cfg):
        """エンジンが VRAM を空けて休んでいるか。"""
        try:
            with urllib.request.urlopen(cfg.base_url + "/v1/models", timeout=5) as r:
                return json.load(r)["data"][0].get("status", {}).get("value") == "unloaded"
        except (OSError, KeyError, IndexError, ValueError, AttributeError):
            return False

    def start(self):
        """起動を始めて、すぐ戻る。準備ができたら ready を知らせる。"""
        cfg, conf = settings(self.mode)
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return
            m = None
            if conf["engine"] != "basalt":      # Basalt のモデルは専用の形なので、[models] には載せていない
                m = cfg.model(conf["model"])
                missing = [str(p) for *_, p in m.files if not p.exists()]
                if missing:
                    raise RuntimeError("モデルのファイルがありません: " + ", ".join(missing))
            live = self.live(cfg)
            if live == conf["model"]:     # 前回の残りや、別の窓で起動したもの
                return self.set("ready")
            if live is not None:
                raise RuntimeError(f"別のモデル({live or '読み込み中'})が動いています。終了してから、もう一度開いてください")
            if m:
                m.settings.update({k: conf[k] for k in ("ctx", "reasoning_effort", "mmproj_gpu") if k in conf})
            if conf["engine"] == "basalt":
                cmd, extra = basalt_command(cfg, conf)
            elif conf["engine"] == "strata":
                cmd, extra = strata_command(cfg, m, conf)
            else:
                cmd, extra = command(cfg, m) + ["--sleep-idle-seconds", str(conf["idle_minutes"] * 60),
                                                *map(str, conf.get("server_args", []))], {}
            self.launch(cfg, cmd, extra, conf.get("start_tries", 1))

    def launch(self, cfg, cmd, extra, tries):
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("wb") as f:
            self.proc = subprocess.Popen(cmd, **extra, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.set("loading")
        threading.Thread(target=self.wait, args=(cfg, self.proc, lambda: self.launch(cfg, cmd, extra, tries - 1), tries), daemon=True).start()

    def wait(self, cfg, proc, again, tries):
        while proc.poll() is None:
            if self.live(cfg):
                self.set("ready")
                break
            time.sleep(0.5)
        while proc.poll() is None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(WATCH_STEP)
            if self.state == "ready" and self.proc is proc and self.resting(cfg):
                # 使われずに VRAM を空けた。エンジンに読み込み直させず、次に使うとき、VRAM の確認からやり直す
                with self.lock:
                    if self.proc is proc:
                        self.kill()
                        self.set("off")
                return
        code = proc.wait()
        with self.lock:
            if self.proc is not proc:      # 自分で止めたか、別のエンジンに載せ替えた
                return
            self.proc = None
            # Basalt は、Windows が割り当てる VRAM の枠のぶれで起動しないことがある(docs/basalt-result.md)。続けて試すと通ることが多い
            full = self.state == "loading" and re.search(r"did not load: .*MiB available", LOG.read_text("utf-8", "replace"))
            if full and tries > 1:
                time.sleep(1)
                return again()
            self.set("off", "VRAM が足りず、モデルを読み込めませんでした。Chrome や Discord など GPU を使うアプリを減らして、もう一度話しかけてください" if full
                     else f"モデルが止まりました(code {code})。記録: {LOG}")

    def stop(self):
        with self.lock:
            self.state = "off"
            self.kill()

    def kill(self):
        """lock を持って呼ぶ。"""
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            # Strata は本体が子プロセスなので、まとめて止める
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            proc.wait()

    def polish(self, raw, conf):
        cfg, _ = settings(self.mode)
        terms = "\n".join(r + (f"(聞き間違い: {'、'.join(w)})" if w else "") for r, w in words())
        body = {"model": conf["model"], "temperature": 0.2, "max_tokens": conf.get("polish_think", 200) + len(raw) * 2,
                "chat_template_kwargs": {"enable_thinking": False}, **conf.get("polish_args", {}),
                "messages": [{"role": "system", "content": (HERE / "polish.md").read_text(encoding="utf-8")},
                             {"role": "user", "content": f"<用語>\n{terms}\n</用語>\n<音声>\n{raw}\n</音声>"}]}
        req = urllib.request.Request(cfg.base_url + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=conf["polish_timeout"]) as r:
            choice = json.load(r)["choices"][0]
        return None if choice.get("finish_reason") == "length" else accept(raw, choice["message"]["content"])


# ---- 音声 ----

class Ear:
    """声を文字にする。ふだんは Kanaria(CPU で約0.1秒)。動かないときは、自動で Whisper(CPU で約4秒)に切り替える。"""

    def __init__(self):
        self.model, self.key, self.where, self.lock, self.used = None, None, None, threading.Lock(), time.time()
        self.kanaria = None      # Kanaria を使っているときだけ入る

    def load(self, conf, whisper=False):
        """whisper=True なら、設定によらず Whisper を使う。"""
        name = "whisper" if whisper or conf["language"] != "ja" else conf.get("ear", "whisper")
        if name not in ("kanaria", "whisper"):
            raise ValueError(f'config.toml の ear は "kanaria" か "whisper" にしてください: {name}')
        key = tuple(conf.get(k) for k in ("ear", "kanaria", "language", "whisper", "whisper_device", "whisper_threads"))
        with self.lock:
            self.used = time.time()
            if self.key == key and (self.model or self.kanaria) and not (whisper and self.kanaria):
                return
            self.model = self.kanaria = None
            os.environ["HF_HUB_OFFLINE"] = "1"      # 音声認識の部品に外部通信をさせない
            if name == "kanaria":
                try:
                    self.kanaria, self.where = ear_kanaria.Kanaria(conf["kanaria"]), "cpu"
                except Exception as e:
                    print("Kanaria を始められないので Whisper を使います:", repr(e), file=sys.stderr, flush=True)
            if not self.kanaria and conf["whisper_device"] == "cuda":
                try:
                    self.open(conf, "cuda", "int8_float16")
                except Exception as e:
                    print("GPU で音声認識を始められないので CPU を使います:", e, file=sys.stderr, flush=True)
            if not self.kanaria and not self.model:
                self.open(conf, "cpu", "int8")
            self.key = key

    def open(self, conf, device, kind):
        if device == "cuda":
            import nvidia
            dll = Path(list(nvidia.__path__)[0]) / "cublas" / "bin"
            os.add_dll_directory(str(dll))
            if str(dll) not in os.environ["PATH"]:
                os.environ["PATH"] = f"{dll};{os.environ['PATH']}"
        import numpy
        from faster_whisper import WhisperModel
        model = WhisperModel(conf["whisper"], device=device, compute_type=kind, cpu_threads=conf["whisper_threads"])
        # 空の音で1回動かす。GPU の不具合はここで分かり、最初の一言も待たされない
        list(model.transcribe(numpy.zeros(16000, dtype="float32"), language=conf["language"])[0])
        self.model, self.where = model, device

    def rest(self, idle_sec):
        """しばらく使っていなければメモリを空ける。次に話すと自動で読み込み直す。"""
        with self.lock:
            if time.time() - self.used > idle_sec:
                self.model = self.kanaria = None

    def hear(self, audio, conf):
        self.load(conf)
        wave = ear_kanaria.decode(audio)      # 壊れた録音は、ここでエラーになる。Whisper に替えても同じなので、切り替えない
        with self.lock:
            if self.kanaria:
                try:
                    return self.kanaria.hear(wave)
                except Exception as e:
                    print("Kanaria で聞き取れなかったので Whisper を使います:", repr(e), file=sys.stderr, flush=True)
                finally:
                    self.used = time.time()
        if self.kanaria:
            self.load(conf, whisper=True)
        with self.lock:
            segs, _ = self.model.transcribe(wave, language=conf["language"], beam_size=conf["whisper_beam"],
                                            vad_filter=True, condition_on_previous_text=False,
                                            hotwords="、".join(r for r, _ in words()) or None)
            text = "".join(s.text for s in segs).strip()
            self.used = time.time()
        return text


# ---- 命令の受け付け ----

class Hub:
    def __init__(self, out):
        self.out, self.out_lock = out, threading.Lock()
        self.llm, self.ear, self.waking = Llm(self.tell), Ear(), threading.Lock()
        self.watches = []  # サンドボックスの見張り
        self.turn = 0      # 新しい起動や停止のたびに増える。古い順番待ちは、これを見てやめる

    def tell(self, **msg):
        with self.out_lock:
            self.out.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self.out.flush()

    def session(self, msg):
        """Claude Code をローカルのモデルにつなぐための環境変数を返す。モデルの準備は待たない。
        lazy(アプリの起動時に復元したタブ)なら、使い始めるまでモデルを読み込まない。"""
        mode = msg.get("mode")
        cfg, conf = settings(mode)
        home = Path(conf["home_dir"])
        prepare_home(home, conf)
        carry_trust(home, msg.get("cwd"))
        if not msg.get("lazy"):
            threading.Thread(target=self.wake_quietly, args=(mode,), daemon=True).start()   # タブはすぐ開き、準備は裏で進める
        name = conf["model"]
        env = {"ANTHROPIC_BASE_URL": cfg.base_url, "ANTHROPIC_AUTH_TOKEN": "local", "ANTHROPIC_MODEL": name,
               **{f"ANTHROPIC_DEFAULT_{k}_MODEL": name for k in ("OPUS", "SONNET", "HAIKU", "FABLE")},
               "CLAUDE_CODE_SUBAGENT_MODEL": name, "CLAUDE_CONFIG_DIR": str(home),
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(claude_window(conf)),
               "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(conf["max_output"]), "CLAUDE_CODE_EFFORT_LEVEL": conf["reasoning_effort"],
               "CLAUDE_CODE_PLUGIN_DIRS": str(Path(__file__).resolve().parent / "cat"),   # 最初の画面の猫
               **conf.get("env", {})}
        out = {"env": env, "model": name, "label": conf["label"], "llm": self.llm.state}
        box = {**conf.get("sandbox", {}), **conf.get("box", {})}
        if box.get("enabled") and msg.get("sandbox"):   # sandbox を知らない版のアプリには、これまでどおり確認つきで動かす
            guide = "\n".join((HERE / f).read_text(encoding="utf-8") for f in ("guide.md", "guide_sandbox.md", *conf.get("guides", [])))
            out["command"] = sandbox.command(msg.get("cwd"), {**conf, **box}, cfg.server["port"], env, guide, msg.get("resume"), bool(msg.get("lazy")))
            c = out["command"]
            self.watches = [w for w in self.watches if not w.done]
            self.watches.append(sandbox.watch(c["box"], [m["outside"] for m in c["mounts"]], Path(box["keep_home"]) / sandbox.names(sandbox.folder(msg.get("cwd")))[1],
                                              lambda text: self.tell(event="state", llm=self.llm.state, error=text, mode=mode)))
        return out

    def wake(self, msg):
        """モデルを載せる。ほかのアプリが VRAM を使っていれば、空くのを待ってから始める(返事は待たせない)。"""
        mode = msg.get("mode")
        engine = settings(mode)[1]["engine"]
        with self.waking:
            if self.llm.engine != engine or self.llm.state == "off":
                self.turn += 1
                turn = self.turn
                self.llm.stop()      # 2つは載らない。載せ替えるときは、先に VRAM を空ける
                self.llm.mode, self.llm.engine = mode, engine
                self.tell(event="state", llm="loading", error=None, mode=mode)
                why = blocked(settings(mode)[1])
                if turn != self.turn:      # 調べている間に、タブが閉じられた
                    pass
                elif why:
                    self.llm.set("waiting", why)
                    threading.Thread(target=self.wait_for_room, args=(turn, mode, why), daemon=True).start()
                else:
                    self.load()
        return {"llm": self.llm.state, "mode": mode}

    def load(self):
        self.warm_ear()  # 先に載せる。llama-server は残った VRAM に合わせて配置を決める
        try:
            self.llm.start()
        except (Exception, SystemExit):
            self.llm.set("off")
            raise

    def wait_for_room(self, turn, mode, said):
        """アプリが閉じられるのを待つ。続けて2回空いていたら始める。"""
        free = 0
        while True:
            time.sleep(WAIT_STEP)
            try:
                why = blocked(settings(mode)[1]) if turn == self.turn else None
                with self.waking:
                    if turn != self.turn:
                        return
                    free = 0 if why else free + 1
                    if free >= 2:
                        return self.load()
                    if why and why != said:
                        said = why
                        self.llm.set("waiting", why)
            except (Exception, SystemExit) as e:
                return self.llm.set("off", str(e))

    def wake_quietly(self, mode):
        try:
            self.wake({"mode": mode})
        except (Exception, SystemExit) as e:
            self.llm.set("off", str(e))

    def warm_ear(self):
        try:
            self.ear.load(settings(self.llm.mode)[1])
        except Exception as e:  # 声を使わない人の邪魔はしない。使うときに同じ理由を返す
            print("音声認識:", e, file=sys.stderr, flush=True)

    def status(self, _):
        conf = settings(self.llm.mode)[1]
        return {"llm": self.llm.state, "error": self.llm.error, "model": conf["model"], "label": conf["label"]}

    def transcribe(self, msg):
        conf = settings(self.llm.mode)[1]
        t0 = time.perf_counter()
        raw = self.ear.hear(base64.b64decode(msg["audio"]), conf)
        t1 = time.perf_counter()
        text, note = raw, None
        if raw and conf["polish"]:
            if self.llm.state == "ready":
                self.tell(event="voice", step="polish", raw=raw)
                try:
                    text = self.llm.polish(raw, conf)
                    if text is None:
                        text, note = raw, "整形で内容が変わりそうだったので、聞き取ったまま入れました"
                except (OSError, ValueError, KeyError) as e:
                    note = f"整形できなかったので、聞き取ったまま入れました({type(e).__name__})"
            else:
                note = "モデルが動いていないので、聞き取ったまま入れました"
        return {"raw": raw, "text": text, "note": note, "auto_send": bool(conf["auto_send"]),
                "device": self.ear.where, "hear_sec": round(t1 - t0, 2), "polish_sec": round(time.perf_counter() - t1, 2)}

    def browser(self, msg):
        return {"url": sandbox.browser(msg.get("box"))}

    def browser_type(self, msg):
        sandbox.type_text(msg.get("box"), msg.get("text"))
        return {}

    def stop(self, _):
        self.turn += 1
        self.close_boxes()
        self.llm.stop()
        self.ear.rest(-1)
        self.tell(event="state", llm="off", error=None, mode=self.llm.mode)
        return {}

    def close_boxes(self):
        if settings()[1].get("sandbox", {}).get("enabled"):
            try:
                sandbox.stop_all()
            except RuntimeError as e:
                print("sandbox:", e, file=sys.stderr, flush=True)
            for w in self.watches:       # 止める直前に書かれた分
                w.look()

    def handle(self, msg):
        fn = {"session": self.session, "wake": self.wake, "status": self.status, "transcribe": self.transcribe, "browser": self.browser, "browser_type": self.browser_type, "stop": self.stop}.get(msg.get("cmd"))
        try:
            if not fn:
                raise ValueError(f"知らない命令です: {msg.get('cmd')}")
            self.tell(id=msg.get("id"), ok=True, **fn(msg))
        except (Exception, SystemExit) as e:   # config.py は設定の誤りを SystemExit で知らせる
            self.tell(id=msg.get("id"), ok=False, error=str(e) or type(e).__name__)

    def rest(self):
        while True:
            time.sleep(60)
            self.ear.rest(settings()[1]["idle_minutes"] * 60)

    def serve(self, lines):
        threading.Thread(target=self.rest, daemon=True).start()
        try:
            for line in lines:
                if line.strip():
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    threading.Thread(target=self.handle, args=(msg,), daemon=True).start()
        finally:
            self.turn += 1
            self.llm.stop()
            self.close_boxes()


def prepare_home(home, conf):
    """ローカル専用の設定フォルダ。普段の Claude Code の履歴、記憶、許可、ログインとは混ぜない。"""
    home.mkdir(parents=True, exist_ok=True)
    state = home / ".claude.json"
    if not state.exists():
        state.write_text(json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}), encoding="utf-8")
    path = home / "settings.json"
    cur = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    new = {**cur, "language": "japanese", "skipWebFetchPreflight": True}
    # こちらはサンドボックスを使わないとき用。auto と bypass は使わせない。危険かどうかの判定まで、このモデル自身がすることになるため
    new["disableAutoMode"] = "disable"
    rules = new["permissions"] = {**cur.get("permissions", {}), "disableBypassPermissionsMode": "disable"}
    if rules.get("defaultMode") not in ("default", "plan", "acceptEdits"):
        rules["defaultMode"] = conf.get("permission_mode", "acceptEdits")
    # 使わない道具(hide_tools)は、説明文だけで文脈の3分の1を埋めるので外す。
    # 検索は Anthropic 側の機能なので、ローカルでは動かない。削除は、編集を自動で許す設定でも必ず確認する
    for kind, wanted in (("deny", ["WebSearch", *conf.get("hide_tools", [])]),
                         ("ask", [f"{t}({c} *)" for t, cs in (("Bash", ("rm", "rmdir", "mv")), ("PowerShell", ("Remove-Item", "rm", "del", "Move-Item"))) for c in cs])):
        rules[kind] = [*rules.get(kind, []), *(w for w in wanted if w not in rules.get(kind, []))]
    # ストリームデックの状態表示など、名前を挙げたフックだけを普段の設定から写す
    source = Path.home() / ".claude" / "settings.json"
    wanted, hooks = conf.get("share_hooks", []), {}
    if wanted and source.exists():
        for event, groups in json.loads(source.read_text(encoding="utf-8")).get("hooks", {}).items():
            keep = [g for g in groups if any(w in h.get("command", "") for h in g.get("hooks", []) for w in wanted)]
            if keep:
                hooks[event] = keep
        new["hooks"] = hooks
    if new != cur or not path.exists():
        path.write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
    guide = home / "CLAUDE.md"
    if not guide.exists():
        guide.write_text((HERE / "guide.md").read_text(encoding="utf-8"), encoding="utf-8")


def carry_trust(home, cwd, source=None):
    """普段の Claude Code で「信頼する」を選んだフォルダだけ、ローカルでも信頼済みにする。初めてのフォルダでは確認が出る。"""
    if not cwd:
        return
    key, path = str(cwd).replace("\\", "/").rstrip("/"), home / ".claude.json"
    try:
        known = json.loads((source or Path.home() / ".claude.json").read_text(encoding="utf-8")).get("projects", {})
        mine = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    entry = mine.setdefault("projects", {}).setdefault(key, {})
    if known.get(key, {}).get("hasTrustDialogAccepted") is True and not entry.get("hasTrustDialogAccepted"):
        entry["hasTrustDialogAccepted"] = True
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(mine, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)


if __name__ == "__main__":
    # 標準入力を別の番号へ移し、元の場所は空にする。入力を待ったままだと、numpy などの読み込みが固まる(Windows)
    lines = os.fdopen(os.dup(0), encoding="utf-8")
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, 0)
    os.close(nul)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    out, sys.stdout = sys.stdout, sys.stderr     # 部品が print しても、やり取りの行に混ざらないようにする
    Hub(out).serve(lines)
