"""delegate.py の確認。GPU もモデルも使わず、模擬サーバーと本物の OpenCode・Docker で動かす。
python -X utf8 -m unittest discover -s scripts -p test_delegate.py
"""
import contextlib
import io
import json
import re
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import delegate  # noqa: E402
from config import Config  # noqa: E402

PLAN = {}   # rounds: 回ごとの {ファイル: 中身}、final: 最後の文章、answer: ask の答え、hook: 依頼が来たときに呼ぶ
SEEN = []
FINAL = "add を直しました。足し算になっています。"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"object":"list","data":[]}')

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        flat = json.dumps(req["messages"], ensure_ascii=False)
        SEEN.append(flat)
        msg = {"role": "assistant", "content": PLAN.get("answer", PLAN.get("final", FINAL))}
        if req.get("tools") and req["messages"][-1]["role"] == "user":
            if hook := PLAN.get("hook"):
                hook()
            i = min(flat.count("確認したところ"), len(PLAN["rounds"]) - 1)
            msg = {"role": "assistant", "content": None, "tool_calls": [{"index": k, "id": f"c{i}_{k}", "type": "function", "function": {
                "name": "write", "arguments": json.dumps({"path": n, "content": s})}} for k, (n, s) in enumerate(PLAN["rounds"][i].items())]}
        head = {"id": "x", "created": 1, "model": "m", "object": "chat.completion.chunk", "usage": {"prompt_tokens": 9, "completion_tokens": 9, "total_tokens": 18}}
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for c in ({"delta": msg, "finish_reason": None}, {"delta": {}, "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}):
            self.wfile.write(b"data: " + json.dumps({**head, "choices": [{"index": 0, **c}]}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


BROKEN = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"
TEST = "from calc import add\nassert add(2, 3) == 5, add(2, 3)\n"


class Delegate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="delegate-test-", ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        self.d = self.tmp / "src"
        self.d.mkdir()
        for n, s in (("calc.py", BROKEN), ("test.py", TEST), (".env", "SECRET=1\n")):
            (self.d / n).write_text(s, encoding="utf-8", newline="\n")
        PLAN.clear()
        SEEN.clear()
        url, tmp = f"http://127.0.0.1:{self.srv.server_address[1]}", self.tmp

        class Fake(Config):
            def __init__(self):
                super().__init__()
                self.base_url = url
                self.raw["agents"]["home_dir"] = str(tmp / "harness/home")

        @contextlib.contextmanager
        def server(cfg, m):
            yield
        for p in (mock.patch.object(delegate, "Config", Fake), mock.patch.object(delegate.agent, "model_server", server)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = delegate.main(list(args))
        s = out.getvalue().rstrip("\n")
        self.assertLessEqual(len(s.splitlines()), 15, s)
        self.assertLessEqual(len(s), 1200, s)
        return code, s

    def code(self, *extra):
        return self.call("code", "add を直して", "--dir", str(self.d), "--test", "python test.py", *extra)

    def result(self, out):
        return json.loads(Path(re.search(r"詳細: (.+)", out)[1]).read_text(encoding="utf-8"))

    def read(self, n):
        return (self.d / n).read_text(encoding="utf-8")

    def test_pass_after_one_failure(self):
        PLAN["rounds"] = [{"calc.py": "def add(a, b):\n    return a * b\n"}, {"calc.py": FIXED, "new.py": "x = 1\n"}]
        code, out = self.code()
        self.assertEqual(code, 0, out)
        self.assertIn("合格(2回", out)
        self.assertIn("実行前のテスト: 通っていなかった", out)
        self.assertIn("calc.py +1 -1", out)
        self.assertIn("モデル: add を直しました。", out)
        self.assertEqual((self.read("calc.py"), self.read("new.py")), (FIXED, "x = 1\n"))
        self.assertEqual([t["ok"] for t in self.result(out)["tries"]], [False, True])

    def test_failure_leaves_dir(self):
        PLAN["rounds"] = [{"calc.py": "def add(a, b):\n    return 0\n", "new.py": "x = 1\n"}]
        code, out = self.code("--tries", "2")
        self.assertEqual(code, 1, out)
        self.assertIn("不合格(2回", out)
        self.assertIn("AssertionError", out)
        self.assertEqual(self.read("calc.py"), BROKEN)
        self.assertFalse((self.d / "new.py").exists())
        self.assertTrue(Path(re.search(r"コピー: (.+)", out)[1], "new.py").is_file())

    def test_conflict_writes_nothing(self):
        PLAN["rounds"] = [{"calc.py": FIXED, "new.py": "x = 1\n"}]
        PLAN["hook"] = lambda: (self.d / "calc.py").write_text("# 人が直した\n", encoding="utf-8")
        code, out = self.code()
        self.assertEqual(code, 2, out)
        self.assertIn("書き戻し中止", out)
        self.assertEqual(self.read("calc.py"), "# 人が直した\n")
        self.assertFalse((self.d / "new.py").exists())

    def test_protected_file_restored(self):
        PLAN["rounds"] = [{"test.py": "pass\n"}, {"calc.py": FIXED}]
        code, out = self.code("--protect", "test*.py")
        self.assertEqual(code, 0, out)
        self.assertIn("保護ファイルを元に戻した: test.py", out)
        self.assertIn("合格(2回", out)
        self.assertEqual((self.read("test.py"), self.read("calc.py")), (TEST, FIXED))

    def test_secret_not_copied_and_no_apply(self):
        PLAN["rounds"] = [{"calc.py": FIXED}]
        code, out = self.code("--no-apply")
        self.assertEqual(code, 0, out)
        work = Path(re.search(r"コピー: (.+)", out)[1])
        self.assertTrue((work / "calc.py").is_file())
        self.assertFalse((work / ".env").exists())
        self.assertEqual(self.read("calc.py"), BROKEN)
        self.assertNotIn("SECRET=1", "".join(SEEN))

    def test_output_is_short(self):
        PLAN["rounds"] = [{f"very_long_file_name_{i:02}_{'x' * 80}.py": "x\n" for i in range(20)}]
        PLAN["final"] = "長い説明" * 2000 + "。"
        code, out = self.call("code", "直して", "--dir", str(self.d), "--tries", "1",
                              "--test", "python -c \"print(('E' * 500 + chr(10)) * 100)\"; exit 1")
        self.assertEqual(code, 1, out)
        self.assertIn("詳細: ", out)

    def test_environment_errors(self):
        for args in (["code", "x", "--dir", str(self.d), "--test", "true", "--image", "no-such-image:1"],
                     ["code", "x", "--dir", str(self.tmp / "none"), "--test", "true"],
                     ["code", "x"], ["ask", "x" * 5000, "--files", "no" * 3000], ["ask", "q", "--files", str(self.d / ".env")]):
            code, out = self.call(*args)
            self.assertEqual(code, 2, out)
            self.assertIn("環境エラー", out)

    def test_ask_bad_citation(self):
        calc = (self.d / "calc.py").as_posix()
        PLAN["answer"] = f"引き算をしています({calc}:2)。calc.py:1 で定義。掛け算は calc.py:99、other.py:3 にあります。"
        code, out = self.call("ask", "add は何をする?", "--files", calc)
        self.assertEqual(code, 0, out)
        warn = out.splitlines()[-1]
        self.assertIn("警告", warn)
        self.assertIn("calc.py:99", warn)
        self.assertIn("other.py:3", warn)
        self.assertNotIn(":2", warn)
        self.assertIn("2|     return a - b", "".join(SEEN))

    def test_ask_split(self):
        big = self.tmp / "big.log"
        big.write_text("".join(f"line {i} " + "a" * 80 + "\n" for i in range(3000)), encoding="utf-8")
        PLAN["answer"] = "big.log:3000 が最後です。" + "長" * 3000
        code, out = self.call("ask", "最後は?", "--files", str(big))
        self.assertEqual(code, 0, out)
        self.assertGreaterEqual(len(SEEN), 3)
        self.assertNotIn("警告", out)


if __name__ == "__main__":
    unittest.main()
