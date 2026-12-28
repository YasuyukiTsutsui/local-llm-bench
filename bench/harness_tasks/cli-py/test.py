import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


def eq(a, b, m):
    assert a == b, f"{m}: 期待 {b!r} / 実際 {a!r}"


class Box:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp())
        self.home = self.root / "home"
        self.cwd = self.root / "cwd"
        self.home.mkdir()
        self.cwd.mkdir()

    def run(self, *args, env=None):
        base = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.home), "PYTHONPATH": "/w", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8", "LANG": "C.UTF-8"}
        return subprocess.run([sys.executable, "-m", "worklog", *map(str, args)], cwd=self.cwd, env={**base, **(env or {})}, capture_output=True, encoding="utf-8", timeout=5)

    def ok(self, *args, env=None):
        r = self.run(*args, env=env)
        eq((r.returncode, r.stderr[-200:]), (0, ""), f"{' '.join(map(str, args))}")
        return r.stdout

    def fail(self, code, *args, env=None):
        before = self.files()
        r = self.run(*args, env=env)
        what = " ".join(map(str, args)) + (f" {env}" if env else "")
        eq(r.returncode, code, f"終了コード {what}")
        eq(r.stdout, "", f"標準出力 {what}")
        assert "error: " in r.stderr and "Traceback" not in r.stderr, f"標準エラー {what}: {r.stderr[-120:]!r}"
        assert r.stderr.startswith(("error: ", "usage:")), f"標準エラーの先頭 {what}: {r.stderr[:80]!r}"
        eq(self.files(), before, f"ファイルが変わった {what}")

    def files(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def put(self, rel, value):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return p

    def get(self, rel="cwd/worklog.json"):
        return json.loads((self.root / rel).read_text(encoding="utf-8"))


def E(i, project, minutes, day="2026-11-05", **more):
    return {"id": i, "project": project, "minutes": minutes, "date": day, "note": "", **more}


def seeded(*entries, rel="cwd/worklog.json"):
    b = Box()
    b.put(rel, {"entries": list(entries)})
    return b


def rep(b, *args, env=None):
    return b.ok("report", *args, env=env).rstrip("\n").split("\n")


SAMPLE = [E(1, "dev", 65, "2026-11-02"), E(2, "design", 720, "2026-11-01"), E(3, "design", 30, "2026-11-03")]


@check("add と list は今のまま")
def _():
    b = Box()
    eq(b.ok("add", " dev ", "65", "--date", "2026-11-02", "--note", "x"), "added 1\n", "add")
    eq(b.ok("list"), "  1  2026-11-02  dev  1:05  x\n", "list")
    eq(b.get()["entries"][0]["project"], "dev", "空白を除く")
    eq(rep(b), ["dev    1:05", "TOTAL  1:05"], "report")


@check("report の桁揃えと並び")
def _():
    b = seeded(*SAMPLE)
    eq(rep(b), ["design  12:30", "dev      1:05", "TOTAL   13:35"], "project")
    eq(rep(b, "--by", "day"), ["2026-11-01  12:00", "2026-11-02   1:05", "2026-11-03   0:30", "TOTAL       13:35"], "day")


@check("同じ合計は名前順")
def _():
    b = seeded(E(1, "b", 10), E(2, "a", 10), E(3, "B", 10))
    eq([x.split()[0] for x in rep(b)], ["B", "a", "b", "TOTAL"], "順")


@check("期間の指定")
def _():
    b = seeded(*SAMPLE)
    eq(rep(b, "--from", "2026-11-02", "--to", "2026-11-03"), ["dev     1:05", "design  0:30", "TOTAL   1:35"], "両端を含む")
    eq(rep(b, "--from", "2027-01-01"), ["TOTAL  0:00"], "なし")


@check("切り上げは1件ずつ")
def _():
    b = seeded(E(1, "a", 1), E(2, "a", 16), E(3, "a", 30))
    eq(rep(b, "--round", "15")[0], "a      1:15", "15")
    eq(rep(b, "--round", "0")[0], "a      0:47", "0")


@check("json の出力")
def _():
    b = seeded(*SAMPLE)
    out = b.ok("report", "--format", "json")
    eq(out.count("\n"), 1, "1行")
    eq(json.loads(out), {"groups": [{"key": "design", "minutes": 750}, {"key": "dev", "minutes": 65}], "total": 815}, "中身")
    eq(json.loads(Box().ok("report", "--format", "json")), {"groups": [], "total": 0}, "空")


@check("report は記録ファイルを作らない")
def _():
    b = Box()
    eq(rep(b), ["TOTAL  0:00"], "report")
    eq(b.ok("list"), "", "list")
    eq(b.files(), {}, "ファイル")


@check("round と format の優先順位")
def _():
    b = seeded(E(1, "a", 1))
    total = lambda *a, **k: rep(b, *a, **k)[-1].split()[-1]
    b.put("home/.worklog.json", {"round": 10, "format": "text", "other": 1})
    eq(total(), "0:10", "ユーザー")
    b.put("cwd/.worklog.json", {"round": 20})
    eq(total(), "0:20", "作業フォルダ")
    eq(total(env={"WORKLOG_ROUND": "30"}), "0:30", "環境変数")
    eq(total(env={"WORKLOG_ROUND": ""}), "0:20", "空の環境変数")
    eq(total("--round", "40", env={"WORKLOG_ROUND": "30"}), "0:40", "オプション")
    eq(total("--round", "0"), "0:01", "0 のオプション")
    b.put("cwd/.worklog.json", {"round": 0})
    eq(total(), "0:01", "0 の設定")


@check("format の設定")
def _():
    b = seeded(E(1, "a", 1))
    b.put("home/.worklog.json", {"format": "json"})
    eq(json.loads(b.ok("report"))["total"], 1, "設定")
    eq(rep(b, "--format", "text")[-1], "TOTAL  0:01", "オプション")
    eq(rep(b, env={"WORKLOG_FORMAT": "text"})[-1], "TOTAL  0:01", "環境変数")


@check("ユーザー設定の場所")
def _():
    b = seeded(E(1, "a", 1))
    b.put("home/.worklog.json", {"round": 10})
    c1 = b.put("c1.json", {"round": 20})
    c2 = b.put("c2.json", {"round": 30})
    eq(rep(b, env={"WORKLOG_CONFIG": str(c1)})[-1], "TOTAL  0:20", "WORKLOG_CONFIG")
    eq(b.ok("--config", c2, "report", env={"WORKLOG_CONFIG": str(c1)}).split()[-1], "0:30", "--config")
    eq(b.ok("--config", c2, "report", env={"WORKLOG_CONFIG": "/nonexistent"}).split()[-1], "0:30", "WORKLOG_CONFIG は読まない")


@check("file の相対パスと優先順位")
def _():
    b = Box()
    b.put("home/.worklog.json", {"file": "u.json"})
    b.ok("add", "a", "1")
    assert (b.home / "u.json").exists(), "ユーザー設定のフォルダから"
    b.put("cwd/sub/c.json", {"file": "d.json"})
    b.ok("--config", "sub/c.json", "add", "a", "1")
    assert (b.cwd / "sub/d.json").exists(), "--config のフォルダから"
    b.put("cwd/.worklog.json", {"file": "p.json"})
    b.ok("add", "a", "1")
    assert (b.cwd / "p.json").exists(), "作業フォルダの設定"
    b.ok("add", "a", "1", env={"WORKLOG_FILE": "e.json"})
    assert (b.cwd / "e.json").exists(), "環境変数"
    b.ok("--file", "f.json", "add", "a", "1", env={"WORKLOG_FILE": "e2.json"})
    assert (b.cwd / "f.json").exists() and not (b.cwd / "e2.json").exists(), "オプション"


@check("壊れた設定は 3")
def _():
    for body in ("{", "[]", {"round": -1}, {"round": "5"}, {"format": "xml"}, {"file": ""}):
        b = seeded(E(1, "a", 1))
        b.put("home/.worklog.json", body)
        b.put("cwd/.worklog.json", {"round": 1, "format": "text", "file": "worklog.json"})
        b.fail(3, "report", "--round", "1")
    b.fail(3, "list")
    b.fail(3, "add", "a", "1")


@check("不正な環境変数と指定した設定がない")
def _():
    b = seeded(E(1, "a", 1))
    b.fail(3, "report", "--round", "1", env={"WORKLOG_ROUND": "x"})
    b.fail(3, "list", env={"WORKLOG_ROUND": "-1"})
    b.fail(3, "add", "a", "1", env={"WORKLOG_FORMAT": "xml"})
    b.fail(3, "report", env={"WORKLOG_CONFIG": "nothing.json"})
    b.fail(3, "--config", "nothing.json", "list")


@check("壊れた記録ファイルは 3")
def _():
    for body in ("{", "[]", '{"entries": {}}', '{"entries": [{"id": "1", "project": "a", "minutes": 1, "date": "2026-11-01"}]}', '{"entries": [{"id": 1}]}'):
        b = Box()
        b.put("cwd/worklog.json", body)
        for args in (("list",), ("report",), ("add", "a", "1"), ("edit", "1", "--note", "x")):
            b.fail(3, *args)
    b = Box()
    (b.cwd / "worklog.json").mkdir()
    b.fail(3, "list")


@check("edit は指定した項目だけ")
def _():
    b = Box()
    b.put("cwd/worklog.json", {"version": 2, "entries": [E(1, "a", 10, note="n", tag="t"), E(2, "b", 20)]})
    eq(b.ok("edit", "1", "--minutes", "15"), "updated 1\n", "出力")
    eq(b.get(), {"version": 2, "entries": [E(1, "a", 15, note="n", tag="t"), E(2, "b", 20)]}, "中身")
    b.ok("edit", "1", "--note", "", "--project", " c ", "--date", "2026-01-31")
    eq(b.get()["entries"][0], E(1, "c", 15, "2026-01-31", note="", tag="t"), "複数")
    b.ok("add", "z", "1")
    eq((b.get()["version"], b.get()["entries"][0]["tag"]), (2, "t"), "add でも残す")


@check("edit の終了コード")
def _():
    b = seeded(E(1, "a", 10))
    b.fail(1, "edit", "9", "--note", "x")
    b.fail(2, "edit", "1")
    b.fail(2, "edit", "x", "--note", "x")
    b.fail(2, "edit", "9", "--minutes", "0")
    b.fail(2, "edit", "1", "--date", "2026-02-30")
    b.fail(2, "edit", "1", "--project", "  ")


@check("add の不正な値は 2")
def _():
    b = seeded(E(1, "a", 10))
    b.fail(2, "add", "  ", "1")
    b.fail(2, "add", "a", "0")
    b.fail(2, "add", "a", "1.5")
    b.fail(2, "add", "a", "1", "--date", "2026-13-01")
    b.fail(2, "add", "a", "1", "--date", "20261101")


@check("report の不正な引数は 2")
def _():
    b = seeded(E(1, "a", 10))
    b.ok("report")
    b.fail(2, "report", "--from", "2026-11-02", "--to", "2026-11-01")
    b.fail(2, "report", "--from", "11/02")
    b.fail(2, "report", "--round", "-1")
    b.fail(2, "report", "--by", "week")
    b.fail(2, "report", "--format", "csv")


def alarm(*_):
    raise TimeoutError("時間切れ")


signal.signal(signal.SIGALRM, alarm)
out = []
for name, fn in CHECKS:
    signal.alarm(12)
    try:
        if not Path("/w/worklog/cli.py").exists():
            raise AssertionError("worklog/cli.py がない")
        fn()
        out.append(f"CHECK ok {name}")
    except BaseException as e:  # noqa
        out.append(f"CHECK ng {name}: " + (f"{type(e).__name__}: {e}".splitlines() or [""])[0][:160])
    finally:
        signal.alarm(0)
good = all(x.startswith("CHECK ok") for x in out)
print("\n".join(out))
print("ALL_OK" if good else "SOME_NG")
sys.exit(0 if good else 1)
