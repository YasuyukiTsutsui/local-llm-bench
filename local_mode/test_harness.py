"""harness/hooks.py の試験。コンテナもモデルも使わない。 python local_mode/test_harness.py"""
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ["HARNESS_STATE"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent / "harness"))
import hooks  # noqa: E402

hooks.look_against = lambda asked: ""      # 外へ出ない

KINDS = {
    "app": ["家計簿アプリを作って。スマホでも使いたい。", "ブロック崩しのゲームを作って", "ローカルファイルで簡単に動くフラッシュゲームを作ってみて", "推しの誕生日を管理できるツールがほしい",
            "作って欲しいアプリがあるんだけど、体重を記録するやつ", "飲食店のホームページを作成してください", "make a todo app", "ポモドーロタイマーを実装して"],
    "research": ["Xをクローリングして、ローカル LLMに関する技術のキャッチアップを行い、実際に見込みがありそうなものを検証して", "RTX 5070 Ti の相場を調べて", "最新の動向をまとめて",
                 "Vite と Next.js の違いは?", "llama.cpp で Muse Glimmer 1.5 の DFlash-2 って Windows でも使える?調べて", "芋づる式に調べて", "この説の根拠を探して", "ホロカのグローリーエコーの買取相場は"],
    "fix": ["server.js のエラーを直して", "合計がおかしいので直して", "このアプリに検索機能を実装して", "main.py のバグを調べて", "テストを追加して", "このコードの型エラーを修正して"],
    "browse": ["Yahoo!天気で東京の明日の天気を見てきて", "https://example.com を開いて、料金を教えて", "サイトにログインして予約状況を見て", "https://example.com のフォームに入力して"],
    None: ["おすすめの寿司ネタを3つ教えて", "できたの?", "ありがとう", "まだ試してるの?", "エロ方面では", "/clear", "このアプリはどうやって作られたの?", "続けて", "他には?", "画像ファイルは何枚ありますか",
           "売る、買うってなに", "アプリの作り方を教えて"],
}


class Route(unittest.TestCase):
    def test_kinds(self):
        wrong = [(k, hooks.kind_of(t), t) for k, ts in KINDS.items() for t in ts if hooks.kind_of(t) != k]
        self.assertEqual(wrong, [])

    def ask(self, sid, text, cwd):
        return hooks.route({"session_id": sid, "prompt": text, "cwd": cwd})

    def test_recipe_once(self):
        d = tempfile.mkdtemp()
        first = self.ask("a", "家計簿アプリを作って", d)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("完成の条件", first)
        self.assertLess(len(first), 9500)      # 1万字を超えると、Claude Code が別のファイルに逃がす
        again = self.ask("a", "色がおかしいので直して", d)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("アプリ作り", again)
        self.assertLess(len(again), 300)
        self.assertIsNone(self.ask("a", "ありがとう", d))

    def test_wishes_after_an_app(self):
        """作ったものへの注文は、もう一度検査する。作る前や、ほかの話には付けない。"""
        ask = lambda sid, text: hooks.route({"session_id": sid, "prompt": text, "cwd": tempfile.gettempdir()})
        self.assertIsNone(ask("wish0", "ボタンを大きくして"))
        ask("wish", "タイマーを作って")
        for text in ("ボタンを大きくして", "音を消せるようにして", "もっと明るい色になってほしい"):
            self.assertIn("アプリ作り", ask("wish", text)["systemMessage"])
        for text in ("ありがとう", "おすすめの寿司ネタは?"):
            self.assertIsNone(ask("wish", text))

    def test_fix_needs_code(self):
        d = Path(tempfile.mkdtemp())
        self.assertIsNone(self.ask("b", "この文章を直して", str(d)))
        (d / "package.json").write_text("{}")
        self.assertIn("コードの修正", self.ask("b", "合計がおかしいので直して", str(d))["systemMessage"])


class Guard(unittest.TestCase):
    def test_upload(self):
        no = lambda c: hooks.guard({"tool_input": {"command": c}}) is not None
        for c in ('curl -s -F "file=@/work/a/x.html" https://0x0.st/', "curl -s --upload-file /work/a.html https://transfer.sh/", "curl -s -T a.html https://file.io/",
                  "curl --data-binary @a.html https://example.com", "scp a.html me@host:/tmp", "gh gist create a.html", "npx localtunnel --port 80"):
            self.assertTrue(no(c), c)
        for c in ("curl -s https://example.com -o a.html", "curl -F f=@a.html http://127.0.0.1:8000/up", "curl -d 'q=1' https://example.com", "curl -sL -A 'Mozilla' --max-time 5 https://e.com", "tar -T list", "node test.js"):
            self.assertFalse(no(c), c)


class Gate(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.sid = self.d.name

    def talk(self, calls, answer, now=None, prompt="お願い", keep=False):
        rows = [{"type": "user", "message": {"content": prompt}}]
        rows += [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": n, "input": i}]}} for n, i in calls]
        f = self.d / "t.jsonl"
        f.write_text("\n".join(json.dumps(r) for r in [*rows, {"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}}]), encoding="utf-8")
        state = hooks.load(self.sid)
        hooks.save(self.sid, {"start": time.time(), **state, "now": now, "blocks": state.get("blocks", 0) if keep else 0})
        return hooks.gate({"session_id": self.sid, "transcript_path": str(f), "cwd": str(self.d), "last_assistant_message": answer})

    def test_talk_ends(self):
        self.assertIsNone(self.talk([], "まぐろです"))

    def test_code_must_run(self):
        edit = ("Edit", {"file_path": "/work/a/cart.js"})
        self.assertIn("動かして確かめて", self.talk([edit], "直しました")["reason"])
        self.assertIsNone(self.talk([edit, ("Bash", {"command": "npm test"})], "直しました"))
        self.assertIsNone(self.talk([("Edit", {"file_path": "/work/a/README.md"})], "直しました"))

    def test_research(self):
        self.assertIn("原文を1つも", self.talk([("Bash", {"command": "search 'a'"})], "そうです https://a.com/x", "research")["reason"])
        read = ("WebFetch", {"url": "https://www.a.com/x/"})
        self.assertIn("URL がない", self.talk([read], "そうです", "research")["reason"])
        self.assertIn("反する話", self.talk([read], "そうです(https://a.com/x)。", "research")["reason"])
        both = [read, ("Bash", {"command": "search -g 'a crash'"})]
        self.assertIn("控えが足りない", self.talk(both, "そうです(https://a.com/x)。", "research")["reason"])
        hooks.SOURCES = self.d
        hooks.NOTES = self.d / "notes.md"
        (self.d / "p.md").write_text("one\nWindows では **落ちる** という報告がある。\n1.2 で直った、と作者が書いている\nthe build is broken on CUDA", encoding="utf-8")
        hooks.NOTES.write_text("- a — p.md:2 「Windows では落ちるという報告」\n- b — p.md:3 「1.2 で直った、と作者が」\n- c — p.md:9 「書いていないことを書いた」", encoding="utf-8")
        self.assertIn("p.md:9", self.talk(both, "そうです(https://a.com/x)。", "research")["reason"])
        hooks.NOTES.write_text("- a — p.md:2 「Windows では落ちるという報告」\n- b — p.md:3 「1.2 で直った、と作者が」\n- c — p.md:4 「build is broken on CUDA」", encoding="utf-8")
        self.assertIsNone(self.talk(both, "そうです(https://a.com/x)。", "research"))
        self.assertIn("https://b.com/y", self.talk([read], "https://a.com/x と https://b.com/y", "research")["reason"])

    def page(self, ok, test):
        p = self.d / "app.html"
        p.write_text("<script>1</script>", encoding="utf-8")
        with open(hooks.STATE / "checked.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"file": str(p.resolve()), "mtime": p.stat().st_mtime * 1000, "ok": ok, "test": 6 if test else 0, "bad": [] if ok else ["横にはみ出す"]}) + "\n")
        return p

    def test_app(self):
        w = ("Write", {"file_path": "x.html"})
        hooks.save(self.sid, {"start": time.time(), "blocks": 0, "polished": True})
        self.page(False, True)
        self.assertIn("横にはみ出す", self.talk([w], "できました", "app")["reason"])
        time.sleep(0.02)
        self.page(True, False)
        self.assertIn("確かめたのは0個", self.talk([w], "できました", "app")["reason"])
        time.sleep(0.02)
        self.page(True, True)
        self.assertIsNone(self.talk([w], "できました", "app"))

    def test_spec_first(self):
        hooks.SPEC = self.d / "spec.md"
        hooks.save(self.sid, {"now": "app"})
        msg = {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": "/home/node/Downloads/a.html"}}
        self.assertIn("設計", json.dumps(hooks.guard(msg), ensure_ascii=False))
        hooks.SPEC.write_text("使う人: 自分\n見た目: 紙\n条件:\n" + "\n".join(f"{i}. する" for i in range(1, 7)), encoding="utf-8")
        self.assertIsNone(hooks.guard(msg))

    def test_nothing_made(self):
        self.assertIn("まだ何も作っていない", self.talk([], "どんなアプリですか?", "app")["reason"])

    def test_limit(self):
        for n in range(hooks.MAX_BLOCKS):
            self.assertEqual((self.talk([], f"質問{n}", "app", keep=True) or {}).get("decision"), "block" if n < 2 else None)
            if n == 2:
                break
        self.assertIsNone(self.talk([], "質問", "app", keep=True))


class Effort(unittest.TestCase):
    """アプリ作りの間だけ、考える深さを上げて渡す。"""

    def setUp(self):
        got = self.got = []

        class Model(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write("答え".encode())

            def log_message(self, *_):
                pass
        self.model = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=self.model.serve_forever, daemon=True).start()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.dir = tempfile.TemporaryDirectory()
        self.p = subprocess.Popen(["node", str(Path(hooks.__file__).with_name("effort.js")), str(self.port), str(self.model.server_address[1])],
                                  env={**os.environ, "HARNESS_STATE": self.dir.name})

    def tearDown(self):
        self.p.kill()
        self.p.wait()
        self.model.shutdown()
        self.model.server_close()
        self.dir.cleanup()

    def ask(self, body):
        end = time.time() + 5
        while True:
            try:
                r = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/messages?beta=true", json.dumps(body).encode(), {"Content-Type": "application/json"})
                return urllib.request.urlopen(r, timeout=5).read().decode()
            except urllib.error.URLError:
                if time.time() > end:
                    raise
                time.sleep(0.05)

    def test_only_while_building_an_app(self):
        body = {"messages": ["あ" * 9000], "output_config": {"effort": "low", "format": 1}}
        self.assertEqual(self.ask(body), "答え")
        self.assertEqual(self.got[-1], body)
        f = Path(self.dir.name) / "effort"
        for text, want in (("medium", "medium"), ("", "low"), ("x; rm", "low")):
            f.write_text(text, encoding="utf-8")
            self.ask(body)
            self.assertEqual(self.got[-1], {**body, "output_config": {"effort": want, "format": 1}})


if __name__ == "__main__":
    unittest.main()
