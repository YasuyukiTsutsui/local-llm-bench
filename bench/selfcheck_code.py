"""課題そのものの検査: 模範解答は合格し、直す前のコードは不合格になるか。"""
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from sandbox import run_test
from tasks_other import CODE


def one(a):
    t, solved = a
    with tempfile.TemporaryDirectory(prefix="llmbench-") as d:
        for n, s in {**t["files"], **(t["solution"] if solved else {})}.items():
            (Path(d) / n).write_text(s, encoding="utf-8", newline="\n")
        ok, out = run_test(t["lang"], d, t["test"])
    return t["id"], solved, ok, out


bad = 0
with ThreadPoolExecutor(3) as ex:
    for i, solved, ok, out in ex.map(one, [(t, s) for t in CODE for s in (True, False)]):
        good = ok == solved
        bad += not good
        print("ok " if good else "NG ", i, "模範" if solved else "元のまま", "" if good and solved else (out.splitlines() or [""])[-1][:160] if good else out)
raise SystemExit(bool(bad))
