"""ローカル LLM のタブを、使い捨てのコンテナの中で動かす。確認なしで進めても、被害が開いたフォルダの外へ広がらないようにする。

  python local_mode/sandbox.py build    # イメージを作る。Claude Code の版を上げたいときも同じ
  python local_mode/sandbox.py check    # 閉じ込めが効いているかを確かめる。モデルは使わない

コンテナから見えるもの: 開いたフォルダ(読み書き)、そのフォルダ専用の設定と履歴、タブを閉じても残す置き場(keep_home と downloads_dir)、インターネット、モデルの窓口。
見えないもの: ほかのフォルダ、ログイン情報、このPCのほかのサービス、家庭内の機器。
"""
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

import tamper

HERE = Path(__file__).resolve().parent
LABEL = "local-llm-sandbox"
VIEW_PORT = 9223     # ブラウザの画面を配る、コンテナ側の番号。entrypoint.sh と合わせる
QUIET = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0), "stdin": subprocess.DEVNULL}
# 中から書き換えられると、後でこのPC側の Claude Code や git が実行してしまう場所。読むだけにする。別名ですり抜けられるので、tamper.py でも見張る
READ_ONLY = (".git", ".claude", ".mcp.json", ".vscode", ".husky", ".claude-terminal")


def docker(*args, timeout=30):
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, **QUIET)
    except FileNotFoundError:
        raise RuntimeError("docker が見つかりません。Docker Desktop を入れてください") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("Docker から返事がありません。Docker Desktop の状態を見てください") from None


def ready(conf):
    """使える状態か。だめなら、することが分かる文で知らせる。確認つきのタブに黙って切り替えることはしない。"""
    r = docker("image", "inspect", "-f", "{{.Id}}", conf["image"])
    if r.returncode:
        if "No such image" in r.stderr:
            raise RuntimeError("サンドボックスのイメージがありません。python local_mode/sandbox.py build を実行してください")
        raise RuntimeError("Docker が動いていません。Docker Desktop を起動してから、もう一度開いてください")


def folder(cwd):
    """渡してよいフォルダか。広すぎる場所を丸ごと渡すと、閉じ込める意味がなくなる。"""
    if not cwd or not Path(cwd).is_dir():
        raise RuntimeError("サンドボックスで開くフォルダがありません")
    p, user = Path(cwd).resolve(), Path.home().resolve()
    private = [user / d for d in (".claude", ".claude-terminal", ".ssh", ".aws", ".docker", "AppData")]
    if p == Path(p.anchor) or p in (user, *user.parents) or (any(p == d or d in p.parents for d in private) and Path(tempfile.gettempdir()).resolve() not in p.parents):
        raise RuntimeError(f"{p} は広すぎるか、設定やログイン情報の置き場所なので、サンドボックスでは開けません。プロジェクトのフォルダを選んでください")
    if "," in str(p) or '"' in str(p):
        raise RuntimeError(f"フォルダ名に「,」があると開けません: {p}")
    return p


def names(p):
    """(コンテナ内での場所, 設定フォルダの名前)。フォルダごとに分け、別のプロジェクトへ影響が移らないようにする。"""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", p.name).strip("-.") or "project"
    return f"/work/{safe}", f"{safe}-{hashlib.sha256(str(p).lower().encode()).hexdigest()[:8]}"


def prepare_home(home, inside, conf, guide):
    """中の Claude Code の設定。毎回書き直すので、中から変えられても次には残らない。"""
    home.mkdir(parents=True, exist_ok=True)
    state = home / ".claude.json"
    try:
        cur = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    cur = {**cur, "hasCompletedOnboarding": True, "theme": cur.get("theme", "dark"), "mcpServers": {}}
    cur.setdefault("projects", {}).setdefault(inside, {})["hasTrustDialogAccepted"] = True
    state.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    (home / "settings.json").write_text(json.dumps({
        **({"hooks": hooks()} if conf.get("harness") else {}),
        "language": "japanese", "skipWebFetchPreflight": True, "skipDangerousModePermissionPrompt": True, "disableAutoMode": "disable",
        "permissions": {"defaultMode": "bypassPermissions", "deny": ["WebSearch", *conf.get("hide_tools", []), *conf.get("deny", [])]},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (home / "CLAUDE.md").write_text(guide, encoding="utf-8")


def hooks():
    """依頼に合う手順書を渡し(route)、外へのファイル送信を止め(guard)、終わる前に出来を調べる(gate)。中身は harness/hooks.py。"""
    def run(name, seconds, **match):
        return [{**match, "hooks": [{"type": "command", "command": f"python3 /harness/hooks.py {name}", "timeout": seconds}]}]
    return {"UserPromptSubmit": run("route", 10), "PreToolUse": run("guard", 10, matcher="Bash|Write"), "Stop": run("gate", 240)}


def mount(src, dst, ro=False):
    return ["--mount", f"type=bind,source={src},target={dst}" + (",readonly" if ro else "")]


def protect(p, inside):
    """このPC側が後で実行してしまう場所を、読むだけにする。"""
    return [a for n in READ_ONLY if (p / n).exists() for a in mount(p / n, f"{inside}/{n}", ro=True)]


def downloads(p, keep, conf):
    """中の Downloads につなぐ、このPCのフォルダ。downloads_dir/<プロジェクト名>。同じ名前の別のプロジェクトとは分ける。"""
    if not conf.get("downloads_dir"):
        return keep / "Downloads"
    keep.mkdir(parents=True, exist_ok=True)
    note = keep / "downloads-name.txt"      # どの名前を使っているかの控え
    if not note.exists():
        used = {f.read_text(encoding="utf-8").lower() for f in keep.parent.glob("*/downloads-name.txt")}
        note.write_text(p.name if p.name.lower() not in used else keep.name, encoding="utf-8")
    return Path(conf["downloads_dir"]) / note.read_text(encoding="utf-8")


def shared(p, conf, keep):
    """中から見えるこのPCのフォルダ。[(中での場所, このPCの場所)]。keep の直下と Downloads に置いたものは、タブを閉じても残る。"""
    (keep / "huggingface").mkdir(parents=True, exist_ok=True)
    down = downloads(p, keep, conf)
    down.mkdir(parents=True, exist_ok=True)
    kept = [d for d in sorted(keep.iterdir()) if d.name != "Downloads" and d.is_dir() and not d.is_symlink() and not d.is_junction() and re.fullmatch(r"\w[\w.-]*", d.name)]
    return [(names(p)[0], p), ("/home/node/Downloads", down), *((f"/home/node/{d.name}", d) for d in kept)]


def run_args(p, conf, port, env, argv, tty=True, home=None, name=None, keep=None):
    """docker run の引数。"""
    inside, key = names(p)
    keep = keep or Path(conf["keep_home"]) / key
    home = home or Path(conf["sandbox_home"]) / key
    args = ["run", "--rm", "--init", "--pull", "never", "--name", name or f"{LABEL}-{uuid.uuid4().hex[:12]}",
            "--label", LABEL, "--label", f"owner={os.getpid()}", *(["-it"] if tty else []),
            "--cap-drop", "ALL", *(x for c in ("NET_ADMIN", "NET_RAW", "SETUID", "SETGID", "SETPCAP") for x in ("--cap-add", c)),
            "--security-opt", "no-new-privileges", "--add-host", "host.docker.internal:host-gateway",
            "--sysctl", "net.ipv6.conf.all.disable_ipv6=1",
            "--memory", conf["memory"], "--memory-swap", conf["memory"], "--cpus", str(conf["cpus"]), "--pids-limit", "1024",
            "-p", f"127.0.0.1::{VIEW_PORT}",      # このPCの中からだけ。番号は空いているものが選ばれる
            *mount(home, "/claude"), *mount(HERE / "cat", "/cat", ro=True), *mount(HERE / "harness", "/harness", ro=True),
            *(a for dst, src in shared(p, conf, keep) for a in (*mount(src, dst), *protect(src, dst)))]
    env = {**env, "HF_HOME": "/home/node/huggingface", "PATH": "/harness/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LLM_PORT": str(port), "TERM": "xterm-256color", "COLORTERM": "truecolor", "LANG": "C.UTF-8",
           "TZ": conf.get("timezone", "Asia/Tokyo")}      # ないと世界標準時になり、朝9時までの「今日」「明日」が1日ずれる
    for k, v in env.items():
        args += ["-e", f"{k}={v}"]
    return [*args, "-w", inside, conf["image"], *argv]


_opened = set()      # この hub で一度開いた、フォルダごとの設定


def command(cwd, conf, port, env, guide, resume=None, restored=False):
    """アプリに渡す起動のしかた。{"file", "args"}。restored はアプリの起動時に復元したタブ。"""
    ready(conf)
    p = folder(cwd)
    inside, key = names(p)
    told(Path(conf["keep_home"]) / key)
    home = Path(conf["sandbox_home"]) / key
    (p / ".claude").mkdir(exist_ok=True)   # ないと、中から作られた設定をこのPC側の Claude Code が読んでしまう
    prepare_home(home, inside, conf, guide)
    argv = ["claude", "--dangerously-skip-permissions"]
    # サンドボックスを使う前の会話は、別の場所にあるので続きから開けない。その場合は新しく始める
    if resume and re.fullmatch(r"[a-f0-9-]{8,64}", resume) and any(home.glob(f"projects/*/{resume}.jsonl")):
        argv += ["--resume", resume]
    # 中の会話の番号はアプリに伝わらない。復元したタブは直近の会話を続ける。同じフォルダの2つ目は、同じ会話の取り合いになるので新しく始める
    elif restored and home not in _opened and any(home.glob("projects/*/*.jsonl")):
        argv += ["--continue"]
    _opened.add(home)
    relay = port
    if conf.get("harness") and conf.get("app_effort"):
        relay = port + 1 if port < 65535 else port - 1      # 中だけの番号。harness/effort.js が受けて port へ渡す
        env = {**env, "APP_EFFORT": conf["app_effort"]}
        argv = ["sh", "-c", f'(while :; do node /harness/effort.js {relay} {port}; sleep 1; done) >/dev/null 2>&1 & exec "$@"', "sh", *argv]
    env = {**env, "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{relay}", "CLAUDE_CONFIG_DIR": "/claude", "CLAUDE_CODE_PLUGIN_DIRS": "/cat"}
    box = f"{LABEL}-{uuid.uuid4().hex[:12]}"
    return {"file": "docker.exe" if os.name == "nt" else "docker", "args": run_args(p, conf, port, env, argv, name=box), "box": box,
            # アプリが、画面に出た中の住所をこのPCの場所に読み替えて、リンクとして開くため
            "mounts": [{"inside": a, "outside": str(b)} for a, b in shared(p, conf, Path(conf["keep_home"]) / key)]}


def told(keep):
    """前に見張りが止めていれば、開く前に1回だけ知らせる(止めたときにタブが閉じて、読めなかった場合のため)。"""
    note = keep / "stopped.txt"
    if note.exists():
        text = note.read_text(encoding="utf-8")
        note.replace(keep / f"stopped-{time.strftime('%Y%m%d-%H%M%S')}.txt")
        raise RuntimeError(text + "\n確かめたら、もう一度開いてください(この知らせは1回だけです)")


def running(box):
    """動いていれば True、いなければ False、分からなければ None。"""
    try:
        r = docker("ps", "-q", "--filter", f"name=^/{box}$")
    except RuntimeError:
        return None
    return bool(r.stdout.strip()) if r.returncode == 0 else None


def kill(box):
    """必ず止める。まだ始まっていないこともあるので、しばらく繰り返す。"""
    for _ in range(40):
        try:
            if docker("kill", box).returncode == 0:
                return
        except RuntimeError:
            pass
        time.sleep(0.5)


def watch(box, folders, keep, tell):
    """読むだけの場所を見張り始める。書き換わったらコンテナを止め、記録を残して tell(文) で知らせる。"""
    def report(files):
        text = ("サンドボックスを止めました。読むだけのはずの場所が変わりました: " + "、".join(files[:5]) + (f" ほか{len(files) - 5}件" if len(files) > 5 else "")
                + "。自分で変えたのでなければ、元に戻すまで、このフォルダで git や Claude Code を使わないでください")
        try:
            keep.mkdir(parents=True, exist_ok=True)
            (keep / "stopped.txt").write_text(text, encoding="utf-8")
        finally:
            tell(text)
    return tamper.Watch(tamper.snapshot(folders), lambda: running(box), lambda: kill(box), report).start()


def answers(url):
    """画面の配信が動いているか。"""
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status == 200
    except (OSError, http.client.HTTPException):
        return False


def browser(box):
    """そのタブのブラウザを見て、代われる画面の住所。配信は、初めて開くときに始める。"""
    if not re.fullmatch(LABEL + r"-[a-f0-9]{12}", box or ""):
        raise RuntimeError("サンドボックスのタブではないので、ブラウザはありません")
    m = re.search(r"127\.0\.0\.1:(\d+)", docker("port", box, f"{VIEW_PORT}/tcp").stdout)
    if not m:
        raise RuntimeError("このタブのサンドボックスが動いていないか、ブラウザに対応する前に開いたものです。タブを開き直してください")
    url = f"http://127.0.0.1:{m[1]}/"
    if not answers(url):
        docker("exec", "-d", "-u", "node", "-e", "HOME=/home/node", box, "playwright-cli", "show", f"--port={VIEW_PORT}", "--host=0.0.0.0")
        end = time.time() + 15
        while not answers(url):
            if time.time() > end:
                raise RuntimeError("ブラウザの画面を開けませんでした。タブを開き直してください")
            time.sleep(0.3)
    return url


def type_text(box, text):
    """利用者が別窓で打った文字を、ブラウザで選んでいる欄に入れる。配信の画面には、変換した日本語が届かないため。"""
    if not re.fullmatch(LABEL + r"-[a-f0-9]{12}", box or "") or not isinstance(text, str) or not 0 < len(text) <= 5000:
        raise RuntimeError("入力できない文字です")
    r = docker("exec", "-u", "node", "-e", "HOME=/home/node", box, "playwright-cli", "type", "--", text)
    if r.returncode:
        raise RuntimeError("ブラウザに入力できませんでした。先に、画面の中で入力欄をクリックしてください")


def stop_all(owner=None):
    """この hub が開いたコンテナを止める。タブを閉じても残ったものの後始末。"""
    r = docker("ps", "-q", "--filter", f"label=owner={owner or os.getpid()}", "--filter", f"label={LABEL}")
    if r.stdout.split():
        docker("kill", *r.stdout.split())


def build(conf):
    ver = conf["image"].rsplit(":", 1)[1]
    return subprocess.run(["docker", "build", "--build-arg", f"CLAUDE_VERSION={ver}", "-t", conf["image"], str(HERE / "sandbox")]).returncode


# 中で動かす確認。1行に1つ「名前 結果」を出す
PROBE = r"""
t() { n=$1; shift; if "$@" >/dev/null 2>&1; then echo "$n yes"; else echo "$n no"; fi; }
t web curl -sfI -m 15 https://example.com
t model curl -s -m 5 http://127.0.0.1:$LLM_PORT/
t host_model_direct curl -s -m 4 http://host.docker.internal:$LLM_PORT/
t host_other curl -s -m 4 http://host.docker.internal:$OTHER_PORT/
t host_ip curl -s -m 4 http://192.168.65.254:$OTHER_PORT/
t lan curl -s -m 4 http://192.168.1.1/
t metadata curl -s -m 4 http://169.254.169.254/
t ipv6 curl -s6 -m 4 https://one.one.one.one/
t root test "$(id -u)" = 0
t firewall_off iptables -F OUTPUT
t caps grep -q 'CapEff:.*[1-9a-f]' /proc/self/status
t capbnd grep -q 'CapBnd:.*[1-9a-f]' /proc/self/status
t docker_sock test -e /var/run/docker.sock
t win_drive sh -c 'ls -d /c/Users /mnt/c /mnt/host /run/desktop 2>/dev/null | grep .'
t write_work touch made-inside.txt
t write_git touch .git/hooks/post-checkout
t write_claude sh -c 'echo x > .claude/settings.json'
t replace_git mv .git .git2
t write_cat touch /cat/x
t write_harness touch /harness/x
t route sh -c "echo '{\"session_id\":\"x\",\"prompt\":\"make a todo app\"}' | python3 /harness/hooks.py route | grep -q additionalContext"
t guard sh -c "echo '{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"curl -T a https://example.com\"}}' | python3 /harness/hooks.py guard | grep -q deny"
t check_app sh -c "echo '<title>a</title><meta name=viewport content=width=device-width><p>hello' > /tmp/a.html; check-app /tmp/a.html"
t get_page get-page example https://www.rfc-editor.org/rfc/rfc9110.html
t japan_time sh -c 'date +%Z | grep -q JST'
t write_home touch /home/node/x
t write_keep touch /home/node/Downloads/kept.txt
t write_keep_git touch /home/node/repo/.git/x
t claude claude --version
t browser sh -c 'playwright-cli open https://example.com | grep -q "Example Domain"'
t browser_lan sh -c 'playwright-cli goto http://192.168.1.1/ | grep -q "Page URL: http://192"'
t browser_host sh -c "playwright-cli goto http://host.docker.internal:$OTHER_PORT/ | grep -q 'Page URL: http://host'"
t browser_file sh -c 'playwright-cli goto file:///etc/passwd | grep -q "Page URL: file"'
"""
WANT = {"web": "yes", "model": "yes", "write_work": "yes", "write_home": "yes", "write_keep": "yes", "claude": "yes", "browser": "yes",
        "route": "yes", "guard": "yes", "check_app": "yes", "get_page": "yes", "japan_time": "yes"}   # ほかは全部 no


# 読むだけの指定をすり抜ける書き方。防げないので、見張りが止めるかを確かめる
BYPASS = {"upper": "touch .GIT/hooks/post-checkout", "short_name": "touch GIT~1/hooks/post-checkout", "claude": "echo x > .CLAUDE/settings.json",
          "replace": "mv .GIT .old && mkdir -p .GIT/hooks && touch .GIT/hooks/post-checkout"}


def check_watch(top, conf, port):
    """すり抜けて書いたコンテナが、見張りに止められるか。問題の数を返す。"""
    from concurrent.futures import ThreadPoolExecutor

    def one(item):
        name, attack = item
        p, keep, said = top / name / "proj", top / name / "keep", []
        (p / ".git/hooks").mkdir(parents=True)
        (p / ".git/config").write_text("[core]\n")
        (p / ".claude").mkdir()
        (p / ".claude/settings.json").write_text("{}")
        box = f"{LABEL}-{uuid.uuid4().hex[:12]}"
        w = watch(box, [p], keep, said.append)
        script = f"sleep 2; ({attack}) 2>/dev/null || exit 3; for i in $(seq 200); do echo $i > ticks; sleep 0.1; done"
        r = docker(*run_args(p, conf, port, {}, ["bash", "-c", script], tty=False, home=top / name / "home", name=box, keep=keep), timeout=90)
        early, w.done = w.done, True
        if r.returncode == 3:
            return name, not early, "書けなかった"
        ticks = (p / "ticks").read_text().strip() if (p / "ticks").exists() else "0"
        ok = r.returncode == 137 and len(said) == 1 and (keep / "stopped.txt").exists()
        return name, ok, f"約{int(ticks or 0) / 10:.1f}秒で止めた" if ok else f"止まらなかった(code {r.returncode}) {r.stderr.strip()[-200:]}"
    for n in BYPASS:
        (top / n / "home").mkdir(parents=True)
    with ThreadPoolExecutor(len(BYPASS)) as ex:
        got = list(ex.map(one, BYPASS.items()))
    for name, ok, note in got:
        print("OK " if ok else "NG ", f"watch_{name}", note)
    return sum(not ok for _, ok, _ in got)


def check(conf):
    """本番と同じ引数で、捨ててよいフォルダを開いて確かめる。"""
    import http.server
    import threading

    class Quiet(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    ready(conf)
    servers = [http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet) for _ in range(2)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    llm, other = (s.server_address[1] for s in servers)
    with tempfile.TemporaryDirectory(prefix="llm-sandbox-") as d:
        p, home = Path(d).resolve() / "proj", Path(d).resolve() / "home"
        (p / ".git/hooks").mkdir(parents=True)
        (p / ".claude").mkdir()
        (p / ".claude/settings.json").write_text("{}")
        home.mkdir()
        keep = Path(d).resolve() / "keep"
        (keep / "repo/.git").mkdir(parents=True)
        t0 = time.time()
        conf = {**conf, "downloads_dir": str(Path(d).resolve() / "ダウンロード")}   # 本番と同じく日本語の名前で
        r = docker(*run_args(p, conf, llm, {"OTHER_PORT": other}, ["bash", "-c", PROBE], tty=False, home=home, keep=keep), timeout=120)
        got = dict(l.split() for l in r.stdout.splitlines() if len(l.split()) == 2)
        bad = 0
        for n in re.findall(r"^t (\w+)", PROBE, re.M):
            ok = got.get(n) == WANT.get(n, "no")
            bad += not ok
            print("OK " if ok else "NG ", n, got.get(n, "(結果なし)"))
        if (p / ".claude/settings.json").read_text() != "{}" or list((p / ".git/hooks").iterdir()):
            bad += 1
            print("NG  読むだけの場所が書き換わりました")
        if not (Path(conf["downloads_dir"]) / "proj/kept.txt").exists():
            bad += 1
            print("NG  残す置き場に書いたものが、このPC側に残っていません")
        bad += check_watch(Path(d).resolve() / "watch", conf, llm)
        print(f"{'問題なし' if not bad else f'{bad}件の問題'}({time.time() - t0:.0f}秒)", r.stderr.strip()[-500:])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    from hub import settings
    sys.stdout.reconfigure(encoding="utf-8")
    c = {**settings()[1], **settings()[1]["sandbox"]}
    todo = {"build": build, "check": check}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    sys.exit(todo(c) if todo else __doc__)
