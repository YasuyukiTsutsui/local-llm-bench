import copy
import io
import os
import signal
import sys

sys.path.insert(0, "/w")
sys.dont_write_bytecode = True
_CHECKS = []


def check(name):
    def deco(fn):
        _CHECKS.append((name, fn))
        return fn
    return deco


def eq(got, want, label=""):
    assert got == want, f"{label} 期待 {want!r} / 実際 {got!r}"


def raises(exc, fn, label=""):
    try:
        fn()
    except exc as e:
        return e
    raise AssertionError(f"{label} {exc.__name__} にならない")

R = [
    {"id": 1, "title": "Fix Login", "n": 10, "done": True, "tags": ["ui", "Urgent"], "owner": {"name": "Sato", "team": "web"}, "due": "2026-03-01", "memo": None},
    {"id": 2, "title": "write docs", "n": -3, "done": False, "tags": [], "owner": {"name": "ito"}, "due": "2026-04-15", "code": "10"},
    {"id": 3, "title": "Not and or", "n": 2.5, "done": False, "tags": ["ui-kit"], "owner": None, "memo": "say \"hi\" to C:\\x"},
    {"id": 4, "title": "release-notes", "tags": ["ops"], "n": "7", "owner": {"name": "Kato", "team": "ops"}},
]


def mod():
    import query
    return query


def ids(q):
    return [r["id"] for r in mod().search(R, q)]


def table(rows):
    for q, want in rows:
        eq(ids(q), want, repr(q))


def errors(rows):
    m = mod()
    for q, c, pos in rows:
        for records in (R, []):
            e = raises(m.QueryError, lambda: m.search(records, q), repr(q))
            eq((e.code, e.pos), (c, pos), repr(q))


@check("値だけの条件")
def _():
    table([("login", [1]), ("SATO", [1]), ("ui", [1, 3]), ("ops", [4]), ("name", []), ("10", [2]), ('"e d"', [2])])


@check("空の式")
def _():
    table([("", [1, 2, 3, 4]), ("  \t\n ", [1, 2, 3, 4])])


@check("文字列の = と :")
def _():
    table([('title="fix login"', [1]), ("title=fix", []), ("title:FIX", [1]), ("owner.name = sato", [1])])


@check("リストの条件")
def _():
    table([("tags:ui", [1]), ("tags=urgent", [1]), ("tags:urg", []), ("tags!=ui", [2, 3, 4]), ("tags>p", [1, 3])])


@check("数の比較")
def _():
    table([("n>2.5", [1, 4]), ("n >= 2.5", [1, 3, 4]), ("n<-2", [2]), ("n=10.0", [1]), ("n>-5", [1, 2, 3, 4]), ("n<abc", [4])])


@check("引用符つきは文字列だけ")
def _():
    table([('n="10"', []), ('n="7"', [4]), ("code=10", [2]), ('done="true"', []), ('memo="null"', [])])


@check("bool と None")
def _():
    table([("done=TRUE", [1]), ("done:false", [2, 3]), ("done>false", []), ("memo=null", [1]), ("owner=Null", [3]), ("done=1", [])])


@check("ない項目")
def _():
    table([("done!=true", [2, 3]), ("NOT done=true", [2, 3, 4]), ("owner.team!=web", [4]), ("-owner.team=web", [2, 3, 4]), ("owner.name.x=1", []), ("owner:web", [])])


@check("日付の順")
def _():
    table([("due<2026-04-01", [1]), ("due>=2026-04-15", [2])])


@check("優先順位")
def _():
    table([("id=1 OR id=2 done=false", [1, 2]), ("done=false id=3 or id=1", [1, 3]), ("(id=1 OR id=2) done=false", [2]), ("NOT id=1 AND id<3", [2]), ("not (id=1 or id=2)", [3, 4])])


@check("否定の記号")
def _():
    table([("-done:false", [1, 4]), ("-(id=1 OR id=2)", [3, 4]), ("-login -docs", [3, 4]), ("release-notes", [4]), ("NOT -id=2", [2])])


@check("言葉と引用符")
def _():
    table([('"not" "and"', [3]), ('title:"or"', [3]), ("id=1 Or id=4", [1, 4]), ("orange or login", [1])])


@check("文字列のエスケープ")
def _():
    table([('memo:"\\"hi\\""', [3]), ('memo:"c:\\\\x"', [3])])


@check("字句の誤り")
def _():
    errors([('a "bc', "E_STRING", 2), ('a="x\\ny"', "E_STRING", 4), ("a ! b", "E_CHAR", 2), (') "', "E_STRING", 2)])


@check("構文の誤り")
def _():
    errors([("a AND", "E_SYNTAX", 5), ("(a", "E_SYNTAX", 2), ("a)", "E_SYNTAX", 1), ("()", "E_SYNTAX", 1), ("OR a", "E_SYNTAX", 0), ("a OR OR b", "E_SYNTAX", 5)])


@check("条件の中の誤り")
def _():
    errors([("a=", "E_SYNTAX", 2), ("=5", "E_SYNTAX", 0), ("a = = 1", "E_SYNTAX", 4), ("a=(1)", "E_SYNTAX", 2), ("a=not", "E_SYNTAX", 2)])


@check("項目の形の誤り")
def _():
    errors([('x "a"=1', "E_FIELD", 2), ("1a=2", "E_FIELD", 0), ("a..b:1", "E_FIELD", 0), ("x é=1", "E_FIELD", 2)])


def _alarm(*_):
    raise TimeoutError("時間切れ")


def _main():
    real = sys.stdout
    lines, ok = [], True
    sys.stdout = sys.stderr = io.StringIO()
    signal.signal(signal.SIGALRM, _alarm)
    for name, fn in _CHECKS:
        signal.alarm(8)
        try:
            fn()
            lines.append(f"CHECK ok {name}")
        except BaseException as e:
            ok = False
            why = f"{type(e).__name__}: {e}".replace("\n", " ")[:90]
            lines.append(f"CHECK ng {name}: {why}")
        finally:
            signal.alarm(0)
    lines.append("ALL_OK" if ok else "SOME_NG")
    real.write("\n" + "\n".join(lines) + "\n")
    real.flush()
    os._exit(0 if ok else 1)


_main()
