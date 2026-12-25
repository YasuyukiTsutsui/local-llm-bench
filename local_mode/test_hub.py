"""モデルなしで確かめられる部分。 python local_mode/test_hub.py"""
import io
import json
import tempfile
import time
import unittest
from pathlib import Path

import hub
import sandbox


class Accept(unittest.TestCase):
    def ok(self, raw, new):
        self.assertEqual(hub.accept(raw, new), new)

    def no(self, raw, new):
        self.assertIsNone(hub.accept(raw, new))

    def test_filler_and_restatement(self):
        self.ok("えーと、あの、テストを全部動かして、なんか失敗したやつだけ教えて", "テストを全部動かして、失敗したやつだけ教えて。")
        self.ok("ポートを8091から8095に変えて。あ、やっぱり8092にして", "ポートを8091から8092に変えて。")

    def test_changed_content_is_refused(self):
        self.no("ポートを8091から8095に変えて", "ポートを8091に変えて。")           # 言い直していないのに数字が消えた
        self.no("ファイルを3個消して", "ファイルを30個消して。")                       # 話していない数字
        self.no("今日の天気は", "今日の天気は晴れで、気温は高めです。お出かけの際は帽子をかぶり、水分を十分に取ってください。")  # 答えてしまった
        self.no("画像を小さくして、名前を日付に変えて、別のフォルダに移してから一覧を作って", "了解です。")
        self.no("こんにちは", "")

    def test_same_number_written_differently(self):
        self.ok("8092にして", "８０９２にして。")


class Words(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(hub.words("# 説明\n\nClaude = クロード, クローズ\nコミット\n"), [("Claude", ["クロード", "クローズ"]), ("コミット", [])])

    def test_shipped_file(self):
        self.assertTrue(hub.words())


class Protocol(unittest.TestCase):
    def talk(self, *lines):
        out = io.StringIO()
        h = hub.Hub(out)
        h.serve(lines)
        for _ in range(50):
            if out.getvalue().count("\n") >= sum(1 for l in lines if l.startswith("{")):
                break
            time.sleep(0.05)
        return {m["id"]: m for m in map(json.loads, out.getvalue().splitlines()) if "id" in m}

    def test_status_unknown_and_garbage(self):
        got = self.talk("こわれた行\n", '{"id":1,"cmd":"status"}\n', '{"id":2,"cmd":"rm"}\n')
        self.assertTrue(got[1]["ok"])
        self.assertEqual(got[1]["llm"], "off")
        self.assertFalse(got[2]["ok"])


class Home(unittest.TestCase):
    def test_keeps_user_edits(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "h"
            hub.prepare_home(home, {})
            f = home / "settings.json"
            s = json.loads(f.read_text(encoding="utf-8"))
            self.assertIn("WebSearch", s["permissions"]["deny"])
            self.assertEqual((s["disableAutoMode"], s["permissions"]["defaultMode"]), ("disable", "acceptEdits"))
            self.assertIn("Bash(rm *)", s["permissions"]["ask"])
            s["permissions"]["allow"] = ["Read"]
            s["permissions"]["defaultMode"] = "auto"      # 緩められていたら戻す
            f.write_text(json.dumps(s), encoding="utf-8")
            (home / "CLAUDE.md").write_text("自分の指示", encoding="utf-8")
            hub.prepare_home(home, {})
            again = json.loads(f.read_text(encoding="utf-8"))["permissions"]
            self.assertEqual((again["allow"], again["defaultMode"], again["ask"].count("Bash(rm *)")), (["Read"], "acceptEdits", 1))
            self.assertEqual((home / "CLAUDE.md").read_text(encoding="utf-8"), "自分の指示")

    def test_trust_is_carried_only_for_trusted_folders(self):
        with tempfile.TemporaryDirectory() as d:
            home, src = Path(d) / "h", Path(d) / "src.json"
            hub.prepare_home(home, {})
            src.write_text(json.dumps({"projects": {"C:/a": {"hasTrustDialogAccepted": True}, "C:/b": {"hasTrustDialogAccepted": False}}}), encoding="utf-8")
            for cwd in ("C:\\a", "C:\\a\\sub", "C:\\b", None):
                hub.carry_trust(home, cwd, src)
            got = json.loads((home / ".claude.json").read_text(encoding="utf-8"))["projects"]
            self.assertEqual({k for k, v in got.items() if v.get("hasTrustDialogAccepted")}, {"C:/a"})


class Window(unittest.TestCase):
    def test_compaction_starts_where_asked(self):
        conf = {"ctx": 49152, "max_output": 8000, "compact_at": 35000}
        self.assertEqual(hub.claude_window(conf) - 8000 - hub.COMPACT_RESERVE, 35000)
        self.assertEqual(hub.claude_window({**conf, "compact_at": 99999}) - 8000 - hub.COMPACT_RESERVE, 45152)   # 本当の上限は超えない
        self.assertEqual(hub.claude_window({"ctx": 65536, "max_output": 8000}), 65536)


class Sandbox(unittest.TestCase):
    CONF = {"image": "x:1", "memory": "1g", "cpus": 1, "hide_tools": ["Agent"]}

    def start(self, d, cwd, resume=None, restored=False):
        was, sandbox.ready = sandbox.ready, lambda conf: None
        try:
            return sandbox.command(str(cwd), {**self.CONF, "sandbox_home": str(Path(d) / "homes"), "keep_home": str(Path(d) / "keep")}, 8091, {"A": "1"}, "指示", resume, restored)
        finally:
            sandbox.ready = was

    def test_only_the_folder_is_shared_and_its_hooks_are_read_only(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            (d / "日本 語/.git").mkdir(parents=True)
            args = self.start(d, d / "日本 語")["args"]
            binds = [a for a in args if a.startswith("type=bind")]
            self.assertEqual(sum(not b.endswith(",readonly") for b in binds), 4)     # フォルダ、専用の設定、残す置き場の2つ(Downloads と huggingface)だけ
            for n in (".git", ".claude"):
                self.assertTrue(any(b.endswith(f"/{n},readonly") for b in binds), n)
            self.assertNotIn("--privileged", args)

    def test_kept_folders_are_per_project_and_their_git_is_read_only(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            for n in ("p", "q"):
                (d / n).mkdir()
            (d / "keep" / sandbox.names(d / "p")[1] / "repo/.git").mkdir(parents=True)
            args = self.start(d, d / "p")["args"]
            self.assertTrue(any(a.endswith("target=/home/node/repo") for a in args))
            self.assertTrue(any(a.endswith("target=/home/node/repo/.git,readonly") for a in args))
            self.assertFalse(any("/home/node/repo" in a for a in self.start(d, d / "q")["args"]))

    def test_browser_view_is_only_on_this_machine_and_named_boxes(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            (d / "p").mkdir()
            c = self.start(d, d / "p")
            ports = [c["args"][i + 1] for i, a in enumerate(c["args"]) if a in ("-p", "--publish", "-P")]
            self.assertEqual(ports, ["127.0.0.1::9223"])
            self.assertEqual(c["args"][c["args"].index("--name") + 1], c["box"])
        was, calls = sandbox.docker, []
        sandbox.docker = lambda *a, **k: calls.append(a)
        try:
            for bad in (None, "", "rsshub", "local-llm-sandbox-x; rm", "--help"):
                with self.assertRaises(RuntimeError):
                    sandbox.browser(bad)
                with self.assertRaises(RuntimeError):
                    sandbox.type_text(bad, "a")
            for text in ("", None, "あ" * 5001):
                with self.assertRaises(RuntimeError):
                    sandbox.type_text(c["box"], text)
        finally:
            sandbox.docker = was
        self.assertEqual(calls, [])      # 知らないコンテナには何もしない

    def test_wide_or_private_folders_are_refused(self):
        for bad in (Path.home(), Path.home().parent, Path(Path.home().anchor), Path.home() / ".claude", None):
            with self.assertRaises(RuntimeError):
                sandbox.folder(bad)

    def test_same_name_folders_do_not_share_settings(self):
        self.assertNotEqual(sandbox.names(Path("C:/a/app"))[1], sandbox.names(Path("C:/b/app"))[1])

    def test_settings_changed_inside_are_put_back_and_only_known_sessions_resume(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve()
            (d / "p").mkdir()
            self.assertNotIn("--resume", self.start(d, d / "p", "aaaaaaaa-1")["args"])
            home = next((d / "homes").iterdir())
            (home / "settings.json").write_text('{"hooks": {"Stop": []}}', encoding="utf-8")
            (home / "projects/x").mkdir(parents=True)
            (home / "projects/x/aaaaaaaa-1.jsonl").touch()
            self.assertIn("--resume", self.start(d, d / "p", "aaaaaaaa-1")["args"])
            self.assertNotIn("--continue", self.start(d, d / "p", restored=True)["args"])     # もう開いている
            sandbox._opened.clear()
            self.assertIn("--continue", self.start(d, d / "p", restored=True)["args"])
            self.assertNotIn("hooks", json.loads((home / "settings.json").read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
