"""サンドボックスの見張り。読むだけにした場所が書き換わったら、コンテナを止めて知らせる。

コンテナには .git などを読むだけで渡しているが、Windows のディスクは名前の大文字と小文字を区別せず、短い別名(GIT~1)もある。
そのため中から .GIT や GIT~1 と書くと、読むだけの指定をすり抜けて書けて、.git の名前も変えられる(2026-12-31 に確認)。
Docker の設定では塞げないので、このPC側から見張る。書き換えそのものは防げず、気づいて止めるまで1秒ほどかかる。
"""
import re
import threading
import time
from pathlib import Path

STEP = 0.5          # 見る間隔(秒)
BIG = 256 * 1024    # これより大きいファイルは、中身でなく大きさと日時を比べる
# .claude-terminal は、アプリ自身がいつも書き換えるので見張れない
WATCHED = (".git", ".claude", ".mcp.json", ".vscode", ".husky")
# Windows 側の普段の git 操作(ブランチを作る、push する)で増える設定。何も実行しないので、違いに数えない
_BRANCH = re.compile(r'\[branch "[^"\\\]\[]*"\]')
_BRANCH_KEY = re.compile(r"\s+(remote|merge|rebase|description|vscode-merge-base|gh-merge-base|github-pr-owner-number)\s*=[^\\]*")


def _config(data):
    """.git/config から、ブランチの追跡設定だけを除いたもの。少しでも違う書き方の行は残す。"""
    out, inside = [], False
    for line in data.decode("utf-8", "replace").splitlines():
        inside = bool(_BRANCH.fullmatch(line)) or (inside and bool(_BRANCH_KEY.fullmatch(line)))
        if not inside:
            out.append(line)
    return "\n".join(out)


def _look(f):
    """ファイルなら中身、フォルダなら番号(作り直すと変わる)。ないときは None。"""
    try:
        s = f.lstat()
        if f.is_symlink() or f.is_junction():
            return ("link", str(f.readlink()))
        if f.is_dir():
            return ("dir", s.st_ino)
        if s.st_size > BIG:
            return ("big", s.st_size, s.st_mtime_ns)
        data = f.read_bytes()
        return ("file", _config(data) if f.name == "config" else data)
    except FileNotFoundError:
        return None


def _files(top):
    """見張るファイル。.git は、git がコマンドを実行するきっかけになる所だけ(中身の記録は普段から変わる)。"""
    yield top
    if not top.is_dir():
        return
    if top.name != ".git":
        for d, dirs, names in top.walk():
            if d == top and top.name == ".claude":
                dirs[:] = [x for x in dirs if x != "worktrees"]     # 作業用の写し。大きく、普段から変わる
            yield from (d / n for n in (*dirs, *names))
        return
    for g in (top, *(c.parent for c in top.glob("modules/**/config"))):
        yield from (g / n for n in ("config", "config.worktree", "commondir", "info/attributes", "hooks"))
        yield from (g / "hooks").rglob("*")
    yield from top.glob("worktrees/*/commondir")
    yield from top.glob("worktrees/*/config.worktree")


def snapshot(roots):
    """今の状態。roots は中から見えるこのPCのフォルダ。守る対象は、始める時点であるものだけ(sandbox.protect と同じ)。"""
    return {f: _look(f) for r in roots for n in WATCHED if (Path(r) / n).exists() for f in _files(Path(r) / n)}


def changed(before):
    """before から変わった場所の一覧。"""
    tops = {next(p for p in (f, *f.parents) if p.name in WATCHED and p in before) for f in before}
    now = {f: _look(f) for f in before}
    now.update({f: _look(f) for t in tops for f in _files(t)})
    # Windows 側で worktree を足したり消したりしただけなら、数えない
    casual = lambda f: f.name == "commondir" and "worktrees" in f.parts and (f not in before or now[f] is None)
    return sorted(str(f) for f in now if now[f] != before.get(f) and not casual(f))


class Watch:
    """1つのコンテナの見張り。alive() は動いていれば True、いなければ False、分からなければ None。"""

    def __init__(self, before, alive, kill, report):
        self.before, self.alive, self.kill, self.report = before, alive, kill, report
        self.lock, self.done, self.blind = threading.Lock(), False, 0

    def look(self):
        """変わっていれば止めて知らせ、True を返す。知らせるのは1回だけ。"""
        with self.lock:
            if self.done:
                return True
            try:
                diff, self.blind = changed(self.before), 0
            except OSError as e:       # 書いている途中など。次に見る。ずっと読めないなら、見張れないので止める
                self.blind += 1
                diff = [f"確かめられません: {e}"] if self.blind >= 20 else []
            if not diff:
                return False
            self.done = True
        try:
            self.kill()
        finally:
            self.report(diff)
        return True

    def run(self, ask_every=10, give_up=3600):
        start, asked, seen = time.time(), 0, False
        while not self.look():
            if time.time() - asked > ask_every:
                up, asked = self.alive(), time.time()
                seen = seen or bool(up)
                if up is False and (seen or time.time() - start > give_up):
                    self.look()       # 終わる直前に書かれた分
                    self.done = True
                    return
            time.sleep(STEP)

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        return self
